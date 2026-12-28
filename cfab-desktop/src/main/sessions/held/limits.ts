// The wait times and sizes of the session code, together so that they can be compared.

/** The next group has to match the runtime's `__init__.py`, `wire.py` and `window.py`. */
export const HELPER_RECORD_VERSION = 1
export const HELPER_PROTO = 1
export const HELPER_MIN_PROTO = 1
export const HELPER_LARGEST_FRAME = 1024 * 1024
export const HELPER_LARGEST_SIDE = 65_535
export const HELPER_PIECE = 64 * 1024
export const HELPER_ESCAPE_WAIT_MS = 20
export const HELPER_QUESTION_WAIT_MS = 1000
export const HELPER_FACTS_WAIT_MS = 1000
export const HELPER_PICTURE_WAIT_MS = 1000

/** The first version whose launcher takes a job and a work. */
export const HELPER_LEAST_VERSION = [1, 0, 3]
export const START_LOOK_EVERY_MS = 100
/** An agent can run held although its record could not be written; nothing else is waited for so long. */
export const START_WAIT_MS = 20_000
/** How long a start waits until its bot has the chosen name. */
export const NAME_WAIT_MS = 5000
export const START_WINDOW_STAYS_MS = 10_000
export const START_WINDOW_COUNTS_MS = 2000
/** The runtime first waits for what the last agent left, and then for the helper. */
export const REOPEN_WAIT_MS = 30_000
/** A reopened agent that says nothing itself counts as running after so long. */
export const REOPEN_PROVES_MS = 2000
/** One conservative observation window for the first request; it never triggers a write to the terminal. */
export const LAUNCH_OBSERVATION_MS = 30_000

export const PROCESS_LOOK_EVERY_MS = 5000
/** How often the helper of a stopped bot is asked whether somebody typed. */
export const INPUT_LOOK_EVERY_MS = 5000
export const SETTLE_EVERY_MS = 10_000
export const CHANGED_EVERY_MS = 100

/** A helper that has taken a connection and says nothing for so long is as good as gone. */
export const WELCOME_WAIT_MS = 5000
/** When a broken connection is tried again, counted from the break. */
export const CONNECT_AGAIN_AT_MS = [250, 1000, 3000]
/** A connection that held for so long starts the counting anew when it breaks. */
export const CONNECTION_HOLDS_AFTER_MS = 5000

export const TYPING_VIEW_FLUSH_MS = 16
export const TYPING_VIEW_FLUSH_BYTES = 64 * 1024
export const WATCHING_VIEW_FLUSH_MS = 300
/** Each join makes the agent draw again, so a tile that is only scrolled past is not let go at once. */
export const WATCHING_VIEW_STAYS_MS = 2000
export const WATCHING_VIEW_MOST_BYTES = 512 * 1024
