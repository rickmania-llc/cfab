# {System Name}

## Summary

{2-3 sentences describing what this system does, its purpose in the project, and its overall importance}

**Complexity:** {Low | Medium | High}

---

## Flow Diagram

```
┌─────────────────┐     ┌─────────────────┐     ┌─────────────────┐
│   Entry Point   │────▶│   Processing    │────▶│     Output      │
│                 │     │                 │     │                 │
└─────────────────┘     └─────────────────┘     └─────────────────┘
        │                      │                       │
        ▼                      ▼                       ▼
   {trigger}             {core logic}            {result}
```

---

## Entry Points

### Primary Entry

| File | Function/Handler | Purpose |
|------|------------------|---------|
| `{path/to/file.ts}` | `{functionName}` | {what triggers this system} |

### Supporting Entries

| File | Function/Handler | Purpose |
|------|------------------|---------|
| `{path/to/file.ts}` | `{functionName}` | {supporting functionality} |
| `{path/to/file.ts}` | `{functionName}` | {supporting functionality} |

---

## Data Flow

### Input

| Source | Data Type | Description |
|--------|-----------|-------------|
| {source} | {type} | {what data comes in} |

### Processing

1. **{Step 1}**: {description}
2. **{Step 2}**: {description}
3. **{Step 3}**: {description}

### Output

| Destination | Data Type | Description |
|-------------|-----------|-------------|
| {destination} | {type} | {what data goes out} |

---

## Key Data Structures

### {StructureName}

```typescript
interface {StructureName} {
  {field1}: {type};    // {description}
  {field2}: {type};    // {description}
}
```

**Used by:** {list of files/functions that use this structure}

---

## Dependencies

### Internal

| Component | Purpose |
|-----------|---------|
| `{path/to/component}` | {how this system uses it} |
| `{path/to/component}` | {how this system uses it} |

### External

| Service/Library | Purpose |
|-----------------|---------|
| {service} | {how this system uses it} |
| {library} | {what it provides} |

---

## Configuration

| Variable/Setting | Location | Purpose |
|------------------|----------|---------|
| `{CONFIG_VAR}` | `{file}` | {what it controls} |
| `{setting}` | `{file}` | {what it controls} |

---

## Error Handling

| Error Condition | Handler | Behavior |
|-----------------|---------|----------|
| {condition} | `{file/function}` | {what happens} |
| {condition} | `{file/function}` | {what happens} |

---

## Notes

### Known Issues

- {issue 1}
- {issue 2}

### Future Improvements

- {improvement 1}
- {improvement 2}

### Related Systems

- [{Related System 1}]({related-system-1}.md)
- [{Related System 2}]({related-system-2}.md)

---

## Navigation

- **Project**: [../overview.md](../overview.md)
- **Code Map**: [../code-map/index.md](../code-map/index.md)
