// Incident console (placeholder while the lab scenarios are brought up in CI).
/** @param {string} id */
export function byId(id) {
  const el = document.getElementById(id);
  if (!el) throw new Error(`missing #${id}`);
  return el;
}
