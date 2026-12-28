// The Wall, in the workbench and in a window of its own.
import { TileGrid, type TileGridProps } from './TileGrid'
import './command-center.css'

export function Wall(props: TileGridProps) {
  return <div className="cfab-wall"><TileGrid {...props} /></div>
}
