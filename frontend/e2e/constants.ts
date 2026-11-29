/** Shared by playwright.config.ts and the specs. */

/** The instant the backend's clock is frozen at (PIXELHUB_FIXED_TIME). */
export const FIXED_TIME = "2026-11-28T09:41:27+00:00";

/** What the clock shows at FIXED_TIME once first-run setup chose Europe/London (24 h). */
export const FIXED_CLOCK_TEXT = "09:41";

/** The admin password the first-run spec sets; the other specs log in with it. */
export const ADMIN_PASSWORD = "e2e correct horse battery";
