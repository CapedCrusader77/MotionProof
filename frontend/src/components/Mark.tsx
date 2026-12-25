/** The position symbol of a drawing, with the actual centre a little off the nominal one. */
export const Mark = () => (
  <svg viewBox="0 0 24 24" aria-hidden="true">
    <g fill="none" stroke="currentColor" strokeWidth="1.7"><circle cx="12" cy="12" r="7.2" /><path d="M12 1v22M1 12h22" /></g>
    <circle cx="14.6" cy="9.4" r="3.3" fill="var(--data)" stroke="var(--mark-ground, var(--bg))" strokeWidth="1" />
  </svg>
);
