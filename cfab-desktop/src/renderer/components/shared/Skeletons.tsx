// Loading placeholders.
import { cx } from './classNames'

interface SkeletonBar {
  width: string | number
  height: number
  marginTop?: number
}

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
