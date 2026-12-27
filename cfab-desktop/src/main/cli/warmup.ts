import { spawnCfab } from './spawn'

/** Runs `cfab --version` at startup so the user's first action finds Python's imports cached. The result is ignored. */
export function fireWarmupPing(cfabDir: string): void {
  void spawnCfab(['--version'], { cfabDir })
}
