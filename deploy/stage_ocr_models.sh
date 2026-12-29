#!/usr/bin/env bash
# Stage the text-recognition models the embedded PDF editor needs.
#
# The editor's web build deliberately ships without the ocrs ONNX models (see
# the upstream docs/releasing.md). Without them the Recognize Text panel fails
# with "Couldn't download the text recognition models: models/text-detection.onnx:
# HTTP 404" and OCR is dead. The models are not in the repo either - they are
# ~12 MB of binary - so they are fetched and verified here.
#
# Run this after every deploy of /opt/lexamplify/pdf-editor (a deploy of that
# directory wipes models/; a frontend-only deploy does not touch it):
#
#     sudo bash deploy/stage_ocr_models.sh
#
# Idempotent: a file already present with the right SHA-256 is left alone.
set -euo pipefail

DEST="${OCR_MODELS_DIR:-/opt/lexamplify/pdf-editor/models}"
BASE="https://ocrs-models.s3-accelerate.amazonaws.com"
OWNER="${OCR_MODELS_OWNER:-www-data:www-data}"

# sha256 verified against the files served live on 2026-12-29.
DETECTION_SHA="a917b23dbd9524b465df7e922641b3ff2981623df4ded5a0234004ef2fee7cfe"
RECOGNITION_SHA="86c145c2edb96c8caed5b1ebb8f44d706408922211451c309c625157dd6061c5"

mkdir -p "$DEST"

stage() {
  local name="$1"
  local want="$2"
  local path="$DEST/$name"
  if [ -f "$path" ] && [ "$(sha256sum "$path" | cut -d' ' -f1)" = "$want" ]; then
    echo "ok (unchanged): $name"
    return 0
  fi
  local tmp
  tmp="$(mktemp)"
  echo "downloading: $name"
  curl -fsSL "$BASE/$name" -o "$tmp"
  local got
  got="$(sha256sum "$tmp" | cut -d' ' -f1)"
  if [ "$got" != "$want" ]; then
    rm -f "$tmp"
    echo "FAILED: $name checksum mismatch (expected $want, got $got)" >&2
    exit 1
  fi
  install -m 644 "$tmp" "$path"
  rm -f "$tmp"
  echo "installed: $name"
}

stage text-detection.onnx "$DETECTION_SHA"
stage text-recognition.onnx "$RECOGNITION_SHA"

# The models are CC BY-SA 4.0; ship the licence and the attribution beside them.
if [ ! -s "$DEST/cc-by-sa-4.0.txt" ]; then
  curl -fsSL "https://creativecommons.org/licenses/by-sa/4.0/legalcode.txt" \
    -o "$DEST/cc-by-sa-4.0.txt" || echo "note: licence text not fetched" >&2
fi
cat > "$DEST/ATTRIBUTION.txt" <<'TXT'
Text detection and recognition models from the ocrs project
(https://github.com/robertknight/ocrs-models), distributed under
Creative Commons Attribution-ShareAlike 4.0 (CC BY-SA 4.0).
The licence text is in cc-by-sa-4.0.txt in this directory.
The models are unmodified.
TXT

chown -R "$OWNER" "$DEST" 2>/dev/null || true
chmod 644 "$DEST"/*.onnx "$DEST"/*.txt 2>/dev/null || true
echo "models staged in $DEST"
ls -l "$DEST"
