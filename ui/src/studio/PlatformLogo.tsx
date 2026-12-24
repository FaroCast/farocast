// Simplified platform marks, drawn in each network's own colour, so a post, comment or number is recognisable at a
// glance. They name the platform; they are not the networks' official artwork.
import { platformName } from "./ui";

function Mark({ p }: { p: string }) {
  switch (p) {
    case "linkedin":
    case "linkedin_newsletter":
    case "linkedin_page":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#0A66C2" />
          <path d="M5.2 8.2h2.2v6.6H5.2zM6.3 4.8a1.25 1.25 0 1 1 0 2.5 1.25 1.25 0 0 1 0-2.5ZM8.9 8.2H11v.9c.4-.6 1.1-1.1 2.2-1.1 2 0 2.4 1.3 2.4 3.1v3.7h-2.2v-3.3c0-.8 0-1.8-1.1-1.8s-1.3.9-1.3 1.7v3.4H8.9z" fill="#fff" />
        </>
      );
    case "x":
    case "twitter":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#0F1419" />
          <path d="M5 4.8h3.1l2.6 3.6 3.1-3.6h1.4l-3.9 4.5 4.6 6h-3.1l-2.8-3.8-3.3 3.8H5.3l4.1-4.7z" fill="#fff" />
        </>
      );
    case "substack":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#FF6719" />
          <path d="M5.5 5h9v1.4h-9zM5.5 7.6h9V9h-9zM5.5 10.2h9v5.6L10 13.3l-4.5 2.5z" fill="#fff" />
        </>
      );
    case "medium":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#111" />
          <ellipse cx="7" cy="10" rx="3.1" ry="3.2" fill="#fff" />
          <ellipse cx="12.4" cy="10" rx="1.5" ry="3" fill="#fff" />
          <ellipse cx="15.2" cy="10" rx=".55" ry="2.7" fill="#fff" />
        </>
      );
    case "youtube":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#FF0000" />
          <path d="M8.2 6.8v6.4l5.4-3.2z" fill="#fff" />
        </>
      );
    case "patreon":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#000" />
          <circle cx="11.6" cy="8.4" r="3.6" fill="#fff" />
          <rect x="4.6" y="4.8" width="2.2" height="10.4" fill="#fff" />
        </>
      );
    case "rumble":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#85C742" />
          <path d="M8 6.5v7l5.5-3.5z" fill="#fff" />
        </>
      );
    case "vimeo":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#17D5FF" />
          <path d="M4.8 7.6 6 9c1-.8 1.5-1 1.8-.2l1.6 5.4c.5 1.2 1.1 1.6 2 .9 1.8-1.4 3.5-3.6 4-5.8.4-2-1-3-3.4-1.6.8-.3 1.6-.1 1.3 1-.3 1.2-1.6 3.1-2.2 3.1-.5 0-1.3-3.8-1.6-4.9-.4-1.3-1.5-1.5-2.6-.7z" fill="#fff" />
        </>
      );
    case "peertube":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#211F1F" />
          <path d="M6 4.5v5.5l4.2-2.75zM6 10v5.5l4.2-2.75zM10.2 7.25v5.5l4.2-2.75z" fill="#F1680D" />
        </>
      );
    case "internet_archive":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#111" />
          <path d="M4.5 5h11v1.3h-11zM5.6 7.2h1.4v6.2H5.6zM9.3 7.2h1.4v6.2H9.3zM13 7.2h1.4v6.2H13zM4.5 14.2h11v1.3h-11z" fill="#fff" />
        </>
      );
    case "instagram":
      return (
        <>
          <defs>
            <linearGradient id="cf-ig" x1="0" y1="20" x2="20" y2="0">
              <stop offset="0" stopColor="#FEDA75" /><stop offset=".35" stopColor="#FA7E1E" />
              <stop offset=".65" stopColor="#D62976" /><stop offset="1" stopColor="#4F5BD5" />
            </linearGradient>
          </defs>
          <rect width="20" height="20" rx="5" fill="url(#cf-ig)" />
          <rect x="4.6" y="4.6" width="10.8" height="10.8" rx="3.2" fill="none" stroke="#fff" strokeWidth="1.5" />
          <circle cx="10" cy="10" r="2.6" fill="none" stroke="#fff" strokeWidth="1.5" />
          <circle cx="13.3" cy="6.7" r=".8" fill="#fff" />
        </>
      );
    case "facebook":
      return (
        <>
          <rect width="20" height="20" rx="10" fill="#1877F2" />
          <path d="M11 16.5v-5h1.7l.3-2H11V8.3c0-.6.2-1 1-1h1V5.6a13 13 0 0 0-1.5-.1c-1.5 0-2.5.9-2.5 2.6v1.4H7.4v2H9v5z" fill="#fff" />
        </>
      );
    case "tiktok":
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#111" />
          <path d="M11 4.5h2c.2 1.5 1.1 2.4 2.5 2.6v2a5 5 0 0 1-2.5-.8v4a3.3 3.3 0 1 1-3.3-3.3h.4v2a1.3 1.3 0 1 0 .9 1.3z" fill="#fff" />
        </>
      );
    default:
      return (
        <>
          <rect width="20" height="20" rx="4" fill="#64748B" />
          <text x="10" y="14" textAnchor="middle" fontSize="10" fontWeight="700" fill="#fff">{(platformName(p)[0] || "?").toUpperCase()}</text>
        </>
      );
  }
}

/** The platform's mark; the newsletter carries a small page badge and a LinkedIn page a small building, so neither is
 * mistaken for the feed. */
export default function PlatformLogo({ platform, size = 20, className = "" }: { platform: string; size?: number; className?: string }) {
  return (
    <span className={`relative inline-flex shrink-0 ${className}`} style={{ width: size, height: size }}>
      <svg viewBox="0 0 20 20" width={size} height={size} role="img" aria-label={platformName(platform)}>
        <Mark p={platform} />
      </svg>
      {platform === "linkedin_newsletter" && (
        <svg viewBox="0 0 10 10" width={size * 0.55} height={size * 0.55} aria-hidden className="absolute -bottom-1 -right-1">
          <rect x=".5" y=".5" width="9" height="9" rx="1.5" fill="#fff" stroke="#0A66C2" />
          <path d="M2.5 3h5M2.5 5h5M2.5 7h3" stroke="#0A66C2" strokeWidth="1" />
        </svg>
      )}
      {platform === "linkedin_page" && (
        <svg viewBox="0 0 10 10" width={size * 0.55} height={size * 0.55} aria-hidden className="absolute -bottom-1 -right-1">
          <rect x=".5" y=".5" width="9" height="9" rx="1.5" fill="#fff" stroke="#0A66C2" />
          <path d="M3 8V2.5h4V8M2 8h6" fill="none" stroke="#0A66C2" strokeWidth="1" />
          <path d="M4 4h.6M5.4 4H6M4 5.6h.6M5.4 5.6H6" stroke="#0A66C2" strokeWidth=".8" />
        </svg>
      )}
    </span>
  );
}

/** Logo and name together, as shown on cards: "LinkedIn newsletter", "Substack". */
export function PlatformTag({ platform, size = 18, className = "" }: { platform: string; size?: number; className?: string }) {
  return (
    <span className={`inline-flex items-center gap-1.5 text-sm font-medium text-ink ${className}`}>
      <PlatformLogo platform={platform} size={size} />
      {platformName(platform)}
    </span>
  );
}
