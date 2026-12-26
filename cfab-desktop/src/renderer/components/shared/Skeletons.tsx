// MarkdownSkeleton + CardSkeleton (RD d8-shared-primitives R1). Both are
// extractions, not ports of a standalone source component:
//
// - `MarkdownSkeleton` was defined INLINE inside
//   `components/knowledge/MarkdownViewer.tsx` (~L221-234) -- pulled out here
//   as its own standalone loading-state component (catalog 3.5) rather than
//   buried in the viewer.
// - `CardSkeleton` is lifted from the inline `EpicListSkeleton` in
//   `components/planning/EpicList.tsx` (~L64-88) -- generalized away the
//   hardcoded "6 cards in a 3-col grid" (a fixed `count` prop + a responsive
//   auto-fill grid) so any consumer's loading grid can size itself.
import { cx } from './classNames'

interface SkeletonBar {
  width: string | number
  height: number
  marginTop?: number
}

// Mirrors the port's exact bar sequence (h-8 w-3/4; h-4 w-full; h-4 w-5/6;
// h-4 w-4/5; h-6 w-1/2 mt-6; h-4 w-full; h-4 w-3/4; h-32 w-full mt-4).
const MARKDOWN_SKELETON_BARS: readonly SkeletonBar[] = [
  { width: '75%', height: 32 },
  { width: '100%', height: 16 },
  { width: '83%', height: 16 },
  { width: '80%', height: 16 },
  { width: '50%', height: 24, marginTop: 24 },
  { width: '100%', height: 16 },
  { width: '75%', height: 16 },
  { width: '100%', height: 128, marginTop: 16 }
]

export function MarkdownSkeleton() {
  return (
    <div className="cfab-markdown-skeleton" aria-hidden="true">
      {MARKDOWN_SKELETON_BARS.map((bar, index) => (
        <span
          key={index}
          className="cfab-skeleton-bar"
          style={{ width: bar.width, height: bar.height, marginTop: bar.marginTop }}
        />
      ))}
    </div>
  )
}

export interface CardSkeletonProps {
  /** How many placeholder cards to render (port hardcoded 6; generalized here). */
  count?: number
  className?: string
}

export function CardSkeleton({ count = 6, className }: CardSkeletonProps) {
  return (
    <div className={cx('cfab-card-skeleton-grid', className)} aria-hidden="true">
      {Array.from({ length: count }, (_, index) => (
        <div key={index} className="cfab-card-skeleton">
          <div className="cfab-card-skeleton__row">
            <span className="cfab-skeleton-bar" style={{ width: '75%', height: 24 }} />
            <span className="cfab-skeleton-bar cfab-skeleton-bar--pill" style={{ width: 64, height: 20 }} />
          </div>
          <div className="cfab-card-skeleton__stack">
            <span className="cfab-skeleton-bar" style={{ width: '100%', height: 16 }} />
            <span className="cfab-skeleton-bar" style={{ width: '100%', height: 16 }} />
          </div>
          <div className="cfab-card-skeleton__row cfab-card-skeleton__row--end">
            <span className="cfab-skeleton-bar cfab-skeleton-bar--pill" style={{ width: 64, height: 20 }} />
            <span className="cfab-skeleton-bar cfab-skeleton-bar--pill" style={{ width: 80, height: 20 }} />
          </div>
        </div>
      ))}
    </div>
  )
}
