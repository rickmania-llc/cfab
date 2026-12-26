// Resolves a `{projectId, docPath}` pair into the cfab-dir-relative file
// path the D:4 WatcherService would classify a write to as (RD d10-
// knowledge-panels R6) -- needed ONLY to construct the `file:{path}` topic
// name `useDocument` subscribes to (`hooks/useKnowledge.ts`); every actual
// READ still goes through `store.getDocument`/`readArtifact` over IPC, never
// this module. Mirrors `src/main/store/pathResolver.ts`'s
// `projectDocRelativePath` convention (strip a leading slash, default a
// bare directory-ish path to its `index.md`) but returns the FULL
// cfab-dir-relative path (main's version returns doc-relative only, then
// joins it against an absolute fs root main-side) since this module has no
// access to -- and no need for -- the real store root.
export function resolveKnowledgeDocFilePath(projectId: string, docPath: string): string {
  const stripped = docPath.replace(/^\/+/, '')
  const relative = stripped.endsWith('.md') ? stripped : `${stripped}/index.md`
  return `knowledge/projects/${projectId}/${relative}`
}
