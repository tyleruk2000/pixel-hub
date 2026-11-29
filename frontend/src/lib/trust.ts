/** How to trust PixelHub's local certificate authority, per platform (Settings → Security). */

export type PlatformId = "macos" | "windows" | "linux" | "firefox" | "ios" | "android" | "chromeos";

export interface TrustGuide {
  readonly id: PlatformId;
  readonly label: string;
  readonly steps: readonly string[];
  /** Commands to paste instead of clicking (optional). */
  readonly commands?: readonly string[];
  readonly note?: string;
}

export const CA_FILE = "pixelhub-local-ca.crt";

export const TRUST_GUIDES: readonly TrustGuide[] = [
  {
    id: "macos",
    label: "macOS",
    steps: [
      `Download ${CA_FILE} and double-click it. Keychain Access opens and adds it to the login keychain.`,
      "In Keychain Access, open Certificates and double-click “PixelHub local CA”.",
      "Compare its SHA-256 fingerprint with the one shown here.",
      "Expand Trust and set “When using this certificate” to Always Trust. Close the window and enter your password.",
    ],
    commands: [`sudo security add-trusted-cert -d -r trustRoot -k /Library/Keychains/System.keychain ${CA_FILE}`],
    note: "Safari, Chrome and Edge use the keychain. Firefox has its own store: see Firefox.",
  },
  {
    id: "windows",
    label: "Windows",
    steps: [
      "Press Win+R, type certmgr.msc and press Enter.",
      "Right-click Trusted Root Certification Authorities → Certificates, then All Tasks → Import…",
      `Choose ${CA_FILE}, keep the store “Trusted Root Certification Authorities” and finish.`,
      "Windows warns that it cannot validate the certificate: check the fingerprint first, then choose Yes.",
    ],
    commands: [`certutil -user -addstore Root ${CA_FILE}`],
    note: "Windows shows a SHA-1 “Thumbprint”; the SHA-256 one is under Details. Chrome and Edge use this store; Firefox has its own.",
  },
  {
    id: "linux",
    label: "Linux",
    steps: [
      "Debian, Ubuntu, Raspberry Pi OS: copy the file to /usr/local/share/ca-certificates/ (the name must end in .crt) and run update-ca-certificates.",
      "Fedora, RHEL: copy it to /etc/pki/ca-trust/source/anchors/ and run update-ca-trust.",
      "Arch and others with p11-kit: trust anchor --store with the file.",
      "Chrome and Chromium on Linux read their own NSS database: add it there too (needs libnss3-tools).",
    ],
    commands: [
      `sudo cp ${CA_FILE} /usr/local/share/ca-certificates/ && sudo update-ca-certificates`,
      `sudo cp ${CA_FILE} /etc/pki/ca-trust/source/anchors/ && sudo update-ca-trust`,
      `sudo trust anchor --store ${CA_FILE}`,
      `certutil -d sql:$HOME/.pki/nssdb -A -t "C,," -n "PixelHub local CA" -i ${CA_FILE}`,
    ],
  },
  {
    id: "firefox",
    label: "Firefox",
    steps: [
      "Open Settings → Privacy & Security, scroll to Certificates and choose View Certificates…",
      `On the Authorities tab choose Import… and pick ${CA_FILE}.`,
      "Tick “Trust this CA to identify websites”, view the certificate to compare the fingerprint, then OK.",
    ],
    note: "On Windows and macOS Firefox can use the system store instead: set security.enterprise_roots.enabled to true in about:config.",
  },
  {
    id: "ios",
    label: "iPhone & iPad",
    steps: [
      "Open this page in Safari on the device (other browsers cannot install profiles), log in and tap Download CA certificate. Allow the download.",
      "Open Settings: tap Profile Downloaded near the top (or General → VPN & Device Management), then Install and enter your passcode.",
      "Then turn on full trust: Settings → General → About → Certificate Trust Settings → switch on “PixelHub local CA”.",
    ],
    note: "Installing the profile alone is not enough: Safari trusts it only after the Certificate Trust Settings switch.",
  },
  {
    id: "android",
    label: "Android",
    steps: [
      "Download the certificate on the device.",
      "Open Settings and search for “CA certificate” (usually Security & privacy → More security settings → Encryption & credentials → Install a certificate → CA certificate).",
      "Choose Install anyway and pick the file. The device may ask you to set a screen lock first.",
    ],
    note: "Chrome trusts user-installed CAs, but most other apps ignore them (Android 7 and later), and Firefox for Android needs “Use third party CA certificates” in its secret settings. Names of menus vary by maker.",
  },
  {
    id: "chromeos",
    label: "ChromeOS",
    steps: [
      "Download the certificate, then open chrome://certificate-manager (older versions: Settings → Privacy and security → Security → Manage certificates).",
      "Under Authorities (or Local certificates → Custom), choose Import and pick the file.",
      "Tick “Trust this certificate for identifying websites” and confirm.",
    ],
  },
];

/** The guide to open first, from the browser's user agent. */
export function guessPlatform(userAgent: string): PlatformId {
  const ua = userAgent.toLowerCase();
  if (/iphone|ipad|ipod/.test(ua)) return "ios";
  if (ua.includes("android")) return "android";
  if (ua.includes("cros")) return "chromeos";
  if (ua.includes("firefox")) return "firefox";
  if (ua.includes("windows")) return "windows";
  if (ua.includes("macintosh") || ua.includes("mac os")) return "macos";
  return "linux";
}
