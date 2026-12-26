// Renderer-owned stable import path; the implementation is shared/pure so
// the deterministic Node harness can exercise it without crossing the
// renderer tsconfig boundary or loading React.
export * from '../../shared/agentLaunchForm'
