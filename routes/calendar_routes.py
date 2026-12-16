"""Calendar, eCourts sync and district lookups.

Moved verbatim out of ``app.py``'s ``create_app()`` (step 3, the calendar group):
``/api/calendar/save``, ``/api/calendar/events``, ``/api/ecourts/sync`` and ``/api/districts``.
Handler names, decorator order, logic and messages are unchanged.

The module deliberately does not import ``app`` at the top (there is no import cycle today and
none is introduced). Each handler that needs an app-level object imports it locally as
``app_module`` and reaches it as ``app_module.<name>``: ``app_module.db`` is the thread-local
SQLite handle that the tests point at a temporary file (patching ``app.db`` therefore still
reaches these handlers), ``app_module.sqlite3`` is the stdlib module, and
``app_module.__file__`` keeps ``/api/districts`` looking in the repository's ``data/`` folder.
``app.logger`` became ``current_app.logger`` — the same logger during a request — because the
Flask instance is local to ``create_app()`` and is not a module attribute.
"""
import json
import os

from flask import Blueprint, current_app, jsonify, request

from utils import model_config

calendar_bp = Blueprint('calendar', __name__)


def _ensure_cal_schema(conn):
    """Make sure calendar_events has the workspace_id column on the connection
    the handlers actually use. init_db migrates a different raw-sqlite handle
    than app.db resolves to at request time (in local dev, instance/database.db
    vs instance/database.db), so the Phase-6 workspace_id column can be missing on
    the handler's DB and 500 every read/write. Idempotent and best-effort."""
    try:
        cols = [r[1] for r in conn.execute("PRAGMA table_info(calendar_events)")]
        if cols and 'workspace_id' not in cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN workspace_id INTEGER")
            conn.commit()
    except Exception:
        pass


@calendar_bp.route('/api/calendar/save', methods=['POST'])
def save_calendar_events():
    import app as app_module
    try:
        data = request.get_json(force=True, silent=True) or {}
        events = data.get('events', [])
        if not isinstance(events, list):
            return jsonify({'error': True, 'message': 'events must be a list.'}), 400

        from utils import tenancy
        conn = app_module.db
        _ensure_cal_schema(conn)
        tenancy.prepare(conn, "calendar", ("calendar_events",), tenancy.current_uid())
        me = tenancy.current_uid()
        c = conn.cursor()
        for event in events:
            if not isinstance(event, dict):
                continue  # skip malformed entries instead of 500-ing on .get
            event_date = event.get('event_date')
            event_type = event.get('event_type')
            title = event.get('title')
            related_case_id = event.get('related_case_id')
            location = event.get('location', '')
            opposing_counsel = event.get('opposing_counsel', '')
            google_event_id = event.get('google_event_id')
            # Phase 6 scoping: stamp new events with the active workspace.
            from utils.workspace_scope import current_workspace_id as _wsid
            _ws = _wsid()
            c.execute('''
                INSERT INTO calendar_events (event_date, event_type, title, related_case_id, location, opposing_counsel, google_event_id, owner_user_id, workspace_id)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ''', (event_date, event_type, title, related_case_id, location, opposing_counsel, google_event_id, me, _ws))
        
        conn.commit()
        return jsonify({"success": True, "message": "Events successfully saved."}), 200
    except Exception as e:
        current_app.logger.error(f"calendar save failed: {e}")
        return jsonify({"error": True, "message": "The events could not be saved. Please try again."}), 500


def _firm_id_for_uid(conn, uid):
    """Best-effort: the firm this user belongs to, for scoping matter hearings."""
    try:
        uid_q = int(uid) if str(uid).isdigit() else uid
        r = conn.execute(
            "SELECT firm_id FROM lpms_members WHERE user_id = ? AND active = 1 LIMIT 1",
            (uid_q,),
        ).fetchone()
        if r is not None:
            try:
                return r['firm_id']
            except Exception:
                return r[0]
    except Exception:
        return None
    return None


def _matter_hearing_events(conn, uid, current_ws, ws_names=None, only_current_ws=False):
    """Matter hearings (lpms_hearings) rendered as calendar-event dicts, so a
    hearing recorded on a matter actually shows up on the Legal Calendar — it
    used to live only on the matter's Hearings tab (lpms_hearings), while the
    calendar read only calendar_events, so court dates silently never appeared.

    Best-effort: ANY failure returns what we have and never breaks the calendar.
    Events are read-only; their id is prefixed 'h' so the calendar DELETE path
    (which keys on an integer PK) cannot touch a hearing owned by the matter."""
    out = []
    try:
        firm_id = _firm_id_for_uid(conn, uid)
        if firm_id is None:
            return out
        rows = conn.execute(
            "SELECT h.id AS hid, h.hearing_date AS hdate, h.hearing_time AS htime, "
            "       h.court AS hcourt, h.purpose AS hpurpose, h.status AS hstatus, "
            "       ca.id AS cid, ca.title AS ctitle, ca.court AS ccourt, "
            "       ca.workspace_id AS cws "
            "FROM lpms_hearings h JOIN lpms_cases ca ON ca.id = h.case_id "
            "WHERE h.firm_id = ? ORDER BY h.hearing_date ASC",
            (firm_id,),
        ).fetchall()
        for row in rows:
            try:
                ws_id = row['cws']
            except Exception:
                ws_id = None
            if only_current_ws and current_ws is not None and ws_id is not None and ws_id != current_ws:
                continue
            hdate = str(row['hdate'] or '')[:10]
            if not hdate:
                continue
            htime = str(row['htime'] or '').strip()
            ev_date = f"{hdate}T{htime}" if (htime and ':' in htime) else hdate
            title = row['ctitle'] or 'Matter'
            if row['hpurpose']:
                title = f"{title} — {row['hpurpose']}"
            out.append({
                "id": f"h{row['hid']}",
                "event_date": ev_date,
                "event_type": "hearing",
                "title": title,
                "related_case_id": (str(row['cid']) if row['cid'] is not None else None),
                "location": (row['hcourt'] or row['ccourt'] or ""),
                "opposing_counsel": None,
                "workspace_id": ws_id,
                "workspace_name": (ws_names or {}).get(ws_id, "") if ws_id else "",
                "is_current_workspace": (ws_id == current_ws) if current_ws is not None else True,
                "source": "matter_hearing",
                "read_only": True,
            })
    except Exception:
        return out
    return out


@calendar_bp.route('/api/calendar/events', methods=['GET'])
def get_calendar_events_all():
    import app as app_module
    try:
        from utils import tenancy
        conn = app_module.db
        conn.row_factory = app_module.sqlite3.Row
        _ensure_cal_schema(conn)
        tenancy.prepare(conn, "calendar", ("calendar_events",), tenancy.current_uid())
        c = conn.cursor()
        # Phase 6 scoping: filter by active workspace when set; legacy
        # rows (workspace_id IS NULL) stay visible until Phase 7 migrates.
        from utils.workspace_scope import current_workspace_id as _wsid
        _ws = _wsid()
        if _ws is not None:
            c.execute(
                "SELECT * FROM calendar_events WHERE owner_user_id=? "
                "AND (workspace_id = ? OR workspace_id IS NULL) "
                "ORDER BY event_date ASC",
                (tenancy.current_uid(), _ws),
            )
        else:
            c.execute(
                "SELECT * FROM calendar_events WHERE owner_user_id=? ORDER BY event_date ASC",
                (tenancy.current_uid(),),
            )
        rows = c.fetchall()
        dict_rows = [dict(row) for row in rows]
        # Union matter hearings (lpms_hearings) scoped to the active workspace.
        dict_rows += _matter_hearing_events(conn, tenancy.current_uid(), _ws, only_current_ws=True)
        return jsonify({"events": dict_rows}), 200
    except Exception as e:
        current_app.logger.error(f"calendar list failed: {e}")
        return jsonify({"error": True, "message": "Your calendar could not be loaded. Please try again."}), 500


@calendar_bp.route('/api/calendar/all-workspace-events', methods=['GET'])
def get_all_workspace_events():
    """Return calendar events from ALL workspaces the user owns, with workspace metadata."""
    import app as app_module
    try:
        from utils import tenancy
        from utils.workspace_scope import current_workspace_id as _wsid
        conn = app_module.db
        conn.row_factory = app_module.sqlite3.Row
        _ensure_cal_schema(conn)
        tenancy.prepare(conn, "calendar", ("calendar_events",), tenancy.current_uid())
        uid = tenancy.current_uid()
        current_ws = _wsid()

        c = conn.cursor()
        c.execute(
            "SELECT * FROM calendar_events WHERE owner_user_id=? ORDER BY event_date ASC",
            (uid,),
        )
        rows = c.fetchall()

        ws_names = {}
        try:
            import sqlite3 as _sq
            _db = app_module.db_path if hasattr(app_module, 'db_path') else 'instance/database.db'
            _conn2 = _sq.connect(os.path.join('instance', 'database.db'))
            _conn2.row_factory = _sq.Row
            for r in _conn2.execute("SELECT id, name FROM workspaces").fetchall():
                ws_names[r['id']] = r['name']
            _conn2.close()
        except Exception:
            pass

        events = []
        for row in rows:
            d = dict(row)
            ws_id = d.get('workspace_id')
            d['workspace_name'] = ws_names.get(ws_id, 'Unknown') if ws_id else 'General'
            d['is_current_workspace'] = (ws_id == current_ws) if current_ws is not None else True
            events.append(d)

        # Union every matter hearing (all workspaces), classified current vs other client.
        events += _matter_hearing_events(conn, uid, current_ws, ws_names=ws_names)
        return jsonify({"events": events}), 200
    except Exception as e:
        current_app.logger.error(f"all-workspace calendar failed: {e}")
        return jsonify({"error": True, "message": "Could not load cross-workspace calendar."}), 500


@calendar_bp.route('/api/calendar/case-synopsis/<int:case_id>', methods=['GET'])
def calendar_case_synopsis(case_id):
    """Return a 2-sentence AI synopsis for a case. Uses shared LLM client (OpenAI/Groq via env)."""
    import sqlite3
    from utils.llm_client import completion as _llm
    try:
        # Cross-firm IDOR guard: the caller must belong to the firm that owns
        # this case before any synopsis data is read. Resolve the caller the
        # same way the other handlers in this module do (tenancy.current_uid()).
        # Deny == 404 (not 403) so we don't disclose that the case exists,
        # matching this handler's existing not-found convention.
        from utils import tenancy
        from utils.access import can_access
        uid = tenancy.current_uid()
        if not can_access(uid, 'lpms_case', case_id, 'view'):
            return jsonify({"found": False}), 404
        conn = sqlite3.connect(os.path.join('instance', 'database.db'))
        conn.row_factory = sqlite3.Row
        case = conn.execute(
            'SELECT title, court, category, case_type, status, priority, case_no, opposite_party '
            'FROM lpms_cases WHERE id=?', (case_id,)
        ).fetchone()
        conn.close()
        if not case:
            return jsonify({"found": False}), 404
        c = dict(case)
        prompt = (
            "You are a legal assistant in an Indian law firm. Give a concise 2-sentence synopsis for this case:\n"
            f"Title: {c.get('title','')}\nCourt: {c.get('court','')}\n"
            f"Category: {c.get('category','')} - {c.get('case_type','')}\n"
            f"Case No: {c.get('case_no','')}\nStatus: {c.get('status','')} | Priority: {c.get('priority','')}\n"
            f"Opposite Party: {c.get('opposite_party') or 'Not recorded'}\n"
            "Focus on the nature of proceedings and the stage of the matter."
        )
        try:
            resp = _llm(
                model=model_config.calendar_parse_model(),
                messages=[{"role": "user", "content": prompt}],
                temperature=0.3, timeout=25,
                _feature="calendar_parse",
            )
            synopsis = (resp["choices"][0]["message"]["content"] or "").strip()
        except Exception:
            synopsis = f"{c.get('title','This matter')} - {c.get('status','pending')} at {c.get('court','the court')}."
        return jsonify({"found": True, "synopsis": synopsis, "case": c}), 200
    except Exception as e:
        current_app.logger.error(f"case synopsis failed: {e}")
        return jsonify({"found": False, "error": str(e)}), 500


@calendar_bp.route('/api/ecourts/sync', methods=['POST'])
def sync_ecourts_cnr():
    # No live eCourts integration is configured. Report that honestly rather
    # than returning a fabricated "3 hearings added" for a limitation-date tool.
    return jsonify({
        "success": False,
        "error": True,
        "message": "Automatic eCourts sync is not connected yet. Add the hearing dates to your calendar manually.",
    }), 501


@calendar_bp.route('/api/districts', methods=['GET'])
def get_districts():
    import app as app_module
    try:
        base_dir = os.path.dirname(os.path.abspath(app_module.__file__))
        primary_path = os.path.join(base_dir, 'data', 'districts.json')
        backup_path  = os.path.join(base_dir, 'data', 'districts_backup.json')
        target_file  = primary_path if os.path.exists(primary_path) else backup_path
        with open(target_file, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return jsonify(data)
    except FileNotFoundError:
        return jsonify({"error": "Database not found. Please run scraper.py first."}), 404
