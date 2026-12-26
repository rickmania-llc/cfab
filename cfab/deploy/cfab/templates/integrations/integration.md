# {Integration Name}

## Summary

{2-3 sentences describing what this integration does and why it exists. Focus on the business/functional purpose, not just the technical mechanism.}

**Type:** {rest_api | graphql | grpc | message_queue | database | websocket | event_stream | file_exchange | shared_auth | custom}  
**Status:** {Active | Deprecated | Planned}  
**Last Verified:** {YYYY-MM-DD}

---

## Participants

| Project | Role | Component | Entry Point |
|---------|------|-----------|-------------|
| {project-id} | {Provider/Client/Producer/Consumer/Shared} | {component name} | {primary file or endpoint} |
| {project-id} | {role} | {component} | {entry point} |

{Add rows for each participating project. Minimum 2 projects required.}

---

## Connection Details

### Protocol & Transport

| Aspect | Value |
|--------|-------|
| **Protocol** | {HTTP/HTTPS, AMQP, gRPC, WebSocket, TCP, etc.} |
| **Format** | {JSON, Protobuf, XML, Binary, etc.} |
| **Authentication** | {JWT, API Key, mTLS, OAuth, Service Account, None} |
| **Base URL / Host** | {endpoint pattern or connection string} |

### Endpoints / Channels

{Document all endpoints, queues, topics, or other connection points involved}

| Name | Type | Description |
|------|------|-------------|
| {endpoint/queue/topic} | {method/direction} | {purpose} |

---

## Data Flow

{ASCII diagram showing data flow between projects. Use box-drawing characters.}

```
┌─────────────────┐                    ┌─────────────────┐
│   {Project A}   │                    │   {Project B}   │
│                 │                    │                 │
│ ┌─────────────┐ │   {connection}     │ ┌─────────────┐ │
│ │ {Component} │ │───────────────────►│ │ {Component} │ │
│ └─────────────┘ │                    │ └─────────────┘ │
└─────────────────┘                    └─────────────────┘
```

{Add additional diagrams for complex flows with multiple steps or bidirectional communication}

---

## Payloads

### {Request / Message / Event}

**From:** {project-id}  
**To:** {project-id}  
{**Endpoint/Queue:** {name} - if applicable}

```json
{
  "field": "type - description"
}
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `fieldName` | string | Yes/No | {what this field represents} |

### {Response / Acknowledgment}

**From:** {project-id}  
**To:** {project-id}

```json
{
  "field": "type - description"
}
```

| Field | Type | Description |
|-------|------|-------------|
| `fieldName` | type | {description} |

{Repeat payload sections for each distinct message type in the integration}

---

## Code References

### {project-id}: {Role}

| Aspect | Location |
|--------|----------|
| **File** | `{relative/path/from/project/root.ext}` |
| **Function/Class** | `{functionName}()` or `{ClassName}` |
| **Purpose** | {what this code does in the integration} |

**Key code elements:**
- `{function/method}` - {brief description}
- `{function/method}` - {brief description}

{Repeat this section for each participating project}

---

## Configuration

### Environment Variables

| Variable | Project(s) | Description | Example |
|----------|------------|-------------|---------|
| `{VAR_NAME}` | {project-id} | {what it configures} | `{example}` |

### Configuration Files

| File | Project | Purpose |
|------|---------|---------|
| `{path/to/config}` | {project-id} | {what it configures} |

---

## Error Handling

| Scenario | Behavior | Recovery |
|----------|----------|----------|
| {error condition} | {what happens} | {how system recovers} |
| Network timeout | {behavior} | {retry/fallback strategy} |
| Invalid payload | {behavior} | {validation response} |
| Service unavailable | {behavior} | {circuit breaker/queue} |

---

## Related Systems

| Project | Related System | Description |
|---------|----------------|-------------|
| {project-id} | [{System Name}](../projects/{project-id}/systems/{slug}.md) | {how it relates} |

---

## Notes

{Historical context, design decisions, known issues, edge cases, planned changes}

- {note}

---

<!-- Template Usage Notes (REMOVE FROM OUTPUT)

REQUIRED SECTIONS:
- Summary (with Type, Status, Last Verified)
- Participants (minimum 2 projects)
- Connection Details
- Data Flow (with ASCII diagram)
- Payloads (at least one direction)
- Code References (for each project)
- Configuration

OPTIONAL SECTIONS (include if relevant):
- Error Handling
- Related Systems
- Notes

ASCII DIAGRAM RULES:
- Use box-drawing characters: ┌ ┐ └ ┘ │ ─ ├ ┤ ┬ ┴ ┼ ► ◄ ▲ ▼
- Maximum width: 80 characters
- Show: projects, components, direction of data flow
- Label connections with protocol/method

PAYLOAD DOCUMENTATION:
- Document to depth needed for understanding
- Always show required vs optional
- Include field types
- Note validation rules that affect behavior

CODE REFERENCE RULES:
- Use relative paths from project root
- Identify entry points and key functions
- Don't use line numbers (they change)
- Maximum 3-4 key functions per component

-->
