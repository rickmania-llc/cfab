// The one place a store image URL is built; every segment is encoded, and the main process decodes them one by one.
import { artifactStorePath, type RunArtifactScope } from '../../shared/runArtifacts'

export function evidenceImageUrl(scope: RunArtifactScope, runId: string, name: string): string {
  const storePath = artifactStorePath(scope, runId, name)
  return `/__store/${storePath.split('/').map(encodeURIComponent).join('/')}`
}

const IMAGE_NAME = /\.(png|jpe?g|gif|webp)$/
const EVIDENCE_NAME = /^evidence\/[^/\s]+\/[^/\s]+\.(png|jpe?g|gif|webp|txt)$/

export function isEvidenceImage(name: string): boolean {
  return IMAGE_NAME.test(name)
}

/** A run-relative evidence file path as the test report writes them, e.g. `evidence/M-1/p1-01-total.png`. */
export function isEvidencePath(text: string): boolean {
  return EVIDENCE_NAME.test(text)
}
