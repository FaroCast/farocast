// The Farocast mark: a lighthouse with its beam. Used in the sidebar, the wizard and the README (docs/assets/logo.svg).
export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden>
      <rect width="32" height="32" rx="8" fill="#13243A" />
      <path d="M16.5 9.5 L29 5.5 L29 13.5 Z" fill="#5FC1B9" opacity="0.55" />
      <path d="M13 11h5l1.6 15h-8.2z" fill="#F3F5F7" />
      <path d="M12.2 18.5h6.6l.35 3h-7.3z" fill="#0E7470" />
      <rect x="12.5" y="8" width="6" height="3.4" rx="1" fill="#5FC1B9" />
      <path d="M13.2 8 L15.5 5.6 L17.8 8z" fill="#F3F5F7" />
      <rect x="9" y="26" width="13" height="2" rx="1" fill="#5FC1B9" />
    </svg>
  );
}
