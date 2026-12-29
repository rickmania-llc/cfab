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
export const CONVERSATIONS_LISTED_EVERY_MS = 10_000
/** How many earlier bots of a work are given at a time. */
export const EARLIER_SHOWN = 50
/** One conservative observation window for the first request; it never triggers a write to the terminal. */
export const LAUNCH_OBSERVATION_MS = 30_000

export const PROCESS_LOOK_EVERY_MS = 5000
/** How often a folder that cannot be watched is read instead. */
export const WATCH_AGAIN_EVERY_MS = 5000
/** How often the helper of a stopped bot is asked whether somebody typed. */
export const INPUT_LOOK_EVERY_MS = 5000
export const SETTLE_EVERY_MS = 10_000
export const CHANGED_EVERY_MS = 100

/** A helper that has taken a connection and says nothing for so long is as good as gone. */
export const WELCOME_WAIT_MS = 5000
/** When a broken connection is tried again, counted from the break. */
export const CONNECT_AGAIN_AT_MS = [250, 1000, 3000]
/** After those, a bot whose helper lives is still tried so often. */
export const FOLLOW_AGAIN_EVERY_MS = 5000
/** Several questions are typed one after the other; what is not answered by then may have arrived or not. */
export const ANSWER_WAIT_MS = 60_000
/** The runtime takes no longer words of one's own. */
export const OWN_WORDS_LIMIT = 4000
export const CARD_STANDS_MS = 500
/** A connection that held for so long starts the counting anew when it breaks. */
export const CONNECTION_HOLDS_AFTER_MS = 5000

export const TYPING_VIEW_FLUSH_MS = 16
export const TYPING_VIEW_FLUSH_BYTES = 64 * 1024
export const WATCHING_VIEW_FLUSH_MS = 300
/** Each join makes the agent draw again, so a tile that is only scrolled past is not let go at once. */
export const WATCHING_VIEW_STAYS_MS = 2000
export const WATCHING_VIEW_MOST_BYTES = 512 * 1024

/** Settling waits for locks and looks at every record. */
export const SESSIONS_TIMEOUT_MS = 30_000
/** The runtime ends so many sessions at a time, and waits so long for each: for the answer, the end and the last output. */
export const SESSIONS_ENDED_AT_ONCE = 8
export const SESSIONS_END_WAIT_MS = 11_000
export const SESSIONS_END_MARGIN_MS = 10_000

/** Quitting waits so long for a start that is not decided, and then for the list of sessions. */
export const QUIT_START_WAIT_MS = 2000
export const QUIT_LIST_WAIT_MS = 1000
/** An older question is sent again: a page that was loaded anew has lost it, and the app could not be closed. */
export const QUIT_QUESTION_COUNTS_MS = 2000

/** What a shell prints so soon after a key is its echo or its list of matches, not a question. */
export const TYPING_ECHO_MS = 2000
/** A guess needs this long a silence before it counts as a stop. */
export const QUIET_AFTER_MS = 15_000
export const NEW_FOR_MS = 30_000
export const UNEXPECTED_FOR_MS = 7 * 24 * 60 * 60 * 1000
/** Counted from one end to the next: after a restart they are written when somebody first looks. */
export const STOPPED_TOGETHER_MS = 2 * 60 * 1000

/** A pointer that lies still in the right bar no longer aims at a face. */
export const STRIP_POINTER_RESTS_MS = 5000

/** A count of an index walks its whole repository. */
export const INDEX_COUNT_EVERY_MS = 10_000
/** How long a screen counts as showing an index after it said so, and how often it says so. */
export const INDEX_SHOWN_FOR_MS = 15_000
export const FILES_EVERY_MS = 5000
export const FLOOR_EVERY_MS = 500
export const INDEX_SHOWN_EVERY_MS = 5000

/** Bots that stop so soon after the first one are told in one alert. */
export const ALERT_WAITS_MS = 3000

export const NOTICE_SHOWN_MS = 8000
/** How long the desktop's notification service has to answer, and how long its answer then holds. */
export const NOTICE_ANSWER_WAIT_MS = 500
export const NOTICE_ANSWER_COUNTS_MS = 1000
export const NOTICE_CLOSE_AGAIN_MS = 5000
export const MEMORY_EVERY_MS = 10_000
