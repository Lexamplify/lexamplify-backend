// LexAmplify — generic walkthrough player, available to every user.
//
// Listens for the `lx:play-walkthrough` window event ({ detail: { id } }),
// fired by the Guides hub. Runs that walkthrough's autoplay via the shared
// demoEngine. (The founder AutoDemo is separate and still handles the full
// gated product tour.)
import { useEffect, useRef, useState, useCallback } from 'react';
import { useNavigate } from 'react-router-dom';
import { makeDriver, injectOverlay, removeOverlay, Cancelled } from './demoEngine.js';
import { WALKTHROUGHS } from './walkthroughs.js';

export default function WalkthroughRunner() {
  const navigate = useNavigate();
  const navRef = useRef(navigate);
  navRef.current = navigate;
  const ctlRef = useRef({ cancelled: false });
  const [running, setRunning] = useState(false);

  const stop = useCallback(() => {
    ctlRef.current.cancelled = true;
    window.__lxDemoRunning = false;
    removeOverlay();
    setRunning(false);
  }, []);

  const run = useCallback(async (id) => {
    const wt = WALKTHROUGHS.find((w) => w.id === id);
    if (!wt || window.__lxDemoRunning) return;
    window.__lxDemoRunning = true;
    ctlRef.current = { cancelled: false };
    setRunning(true);
    injectOverlay(stop);
    const d = makeDriver(ctlRef.current, (p) => navRef.current(p));
    try {
      await wt.run(d);
    } catch (e) {
      if (!(e instanceof Cancelled)) console.warn('[walkthrough]', e);
    } finally {
      if (!ctlRef.current.cancelled) {
        window.__lxDemoRunning = false;
        removeOverlay();
        setRunning(false);
      }
    }
  }, [stop]);

  useEffect(() => {
    const h = (e) => run(e.detail?.id);
    window.addEventListener('lx:play-walkthrough', h);
    return () => window.removeEventListener('lx:play-walkthrough', h);
  }, [run]);

  useEffect(() => {
    if (!running) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') stop(); };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [running, stop]);

  useEffect(() => () => {
    ctlRef.current.cancelled = true;
    window.__lxDemoRunning = false;
    removeOverlay();
  }, []);

  return null;
}
