// The D:8 shared-primitives module barrel (RD d8-shared-primitives R1).
// Every primitive in this feature is imported from here by knowledge,
// planning, factory, code, chrome, and ambient consumers -- one public
// surface. Once shipped, every export here is frozen: renaming or removing
// one is a breaking change to every downstream consumer (D:7, D:9-D:15),
// not a local refactor (plan Cross-Cutting Concerns -- Backward
// Compatibility).
//
// Side-effect CSS imports load exactly once, however many individual
// component modules a bundler graph pulls in independently of this barrel.
import './tokens.css'
import './shared.css'

export { StatusBadge, ProgressBadge, statusConfig } from './StatusBadge'
export type { StatusBadgeProps, StatusBadgeEntityType, ProgressBadgeProps } from './StatusBadge'

export { StatusFilter } from './StatusFilter'
export type { StatusFilterProps, StatusFilterMode } from './StatusFilter'

export { Tabs, TabsList, Tab, TabPanel } from './Tabs'
export type { TabsProps, TabsListProps, TabProps, TabPanelProps } from './Tabs'

export { ViewToggle } from './ViewToggle'
export type { ViewToggleProps, ViewToggleOption, ViewMode } from './ViewToggle'

export { MarkdownSkeleton, CardSkeleton } from './Skeletons'
export type { CardSkeletonProps } from './Skeletons'

export { EmptyState } from './EmptyState'
export type { EmptyStateProps } from './EmptyState'

export { EntityChip } from './EntityChip'
export type { EntityChipProps } from './EntityChip'

export { ContextMenu } from './ContextMenu'
export type { ContextMenuProps, ContextMenuItem } from './ContextMenu'

export { ConfirmDialog } from './ConfirmDialog'
export type { ConfirmDialogProps } from './ConfirmDialog'

export { ToastLayer } from './ToastLayer'
export {
  toast,
  dismissToast,
  toastCliError,
  toastCliSuccess,
  toastWatcherWarning,
  useToastStore
} from './useToast'
export type { ToastInput, ToastRecord, ToastVariant } from './useToast'

export { VerdictBadge } from './VerdictBadge'
export { ReviewBadge } from './ReviewBadge'
export type { VerdictBadgeProps, VerdictKind } from './VerdictBadge'

export { SearchField } from './SearchField'
export type { SearchFieldProps } from './SearchField'

export { DiffBlock } from './DiffBlock'
export type { DiffBlockProps } from './DiffBlock'

export { MarkdownViewer } from './MarkdownViewer'
export type { MarkdownViewerProps } from './MarkdownViewer'
