/*
 * The bottom-right corner of the app shell is shared by three fixed controls
 * that are mounted as independent siblings in shell/Shell.jsx: the help button,
 * the founder "Play live demo" launcher, and the notification toast.
 *
 * Each of them used to hard-code its own offset, and two landed on exactly the
 * same spot (bottom 20 / right 20) — the demo pill carries a near-maximum
 * z-index, so it sat squarely on top of the help button and swallowed its
 * clicks. Keeping the offsets here means the corner has one owner: to add
 * another control, give it a slot rather than guessing a number.
 *
 * Slots stack upwards from the bottom edge, 12px apart.
 *   help  48px circle -> 20 .. 68
 *   demo  ~40px pill  -> 80 .. 120
 *   toast                132 and up
 */
export const CORNER_RIGHT = 20;

export const CORNER_BOTTOM = {
  help: 20,
  demo: 80,
  toast: 132,
};
