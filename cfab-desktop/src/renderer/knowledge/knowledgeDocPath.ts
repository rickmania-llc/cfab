// The store-relative path of a project document, given to `MarkdownViewer` so that relative links resolve.
// The leading-slash and `index.md` rules are those of main's `projectDocRelativePath`.
export function resolveKnowledgeDocFilePath(projectId: string, docPath: string): string {
  const stripped = docPath.replace(/^\/+/, '')
  const relative = stripped.endsWith('.md') ? stripped : `${stripped}/index.md`
  return `knowledge/projects/${projectId}/${relative}`
}
