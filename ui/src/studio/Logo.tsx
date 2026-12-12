// The Farocast mark: a lighthouse broadcasting from its lantern. Used in the sidebar, the wizard and the README (docs/assets/logo.svg).
export function LogoMark({ size = 32 }: { size?: number }) {
  return (
    <svg viewBox="0 0 32 32" width={size} height={size} aria-hidden>
      <rect width="32" height="32" rx="8" fill="#13243A" />
      <g fill="none" strokeWidth="1.5" strokeLinecap="round">
      <path d="M20.50 7.50 A5.2 5.2 0 0 1 20.50 12.70" stroke="#5FC1B9" strokeOpacity="1" />
      <path d="M11.50 7.50 A5.2 5.2 0 0 0 11.50 12.70" stroke="#5FC1B9" strokeOpacity="1" />
      <path d="M22.93 6.10 A8.0 8.0 0 0 1 22.93 14.10" stroke="#5FC1B9" strokeOpacity="0.8" />
      <path d="M9.07 6.10 A8.0 8.0 0 0 0 9.07 14.10" stroke="#5FC1B9" strokeOpacity="0.8" />
      <path d="M25.35 4.70 A10.8 10.8 0 0 1 25.35 15.50" stroke="#5FC1B9" strokeOpacity="0.6" />
      <path d="M6.65 4.70 A10.8 10.8 0 0 0 6.65 15.50" stroke="#5FC1B9" strokeOpacity="0.6" />
      </g>
      <path d="M13.6 13h4.8l1.6 13.5h-8z" fill="#F3F5F7" />
      <path d="M12.95 18.5h6.1l.3 2.5h-6.7z" fill="#0E7470" />
      <rect x="12.6" y="12" width="6.8" height="1.4" rx=".5" fill="#F3F5F7" />
      <rect x="13.5" y="8.2" width="5" height="3.8" rx=".8" fill="#5FC1B9" />
      <path d="M13 8.2 16 5.4 19 8.2z" fill="#F3F5F7" />
      <rect x="8" y="26.5" width="16" height="2" rx="1" fill="#5FC1B9" />
    </svg>
  );
}
