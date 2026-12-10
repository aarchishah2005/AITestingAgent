Write ONE {{framework}} test file for the {{kind}} below.

Facts:
- target file: {{target_path}} ({{language}})
- import the target from the test file as: {{import_path}}
- test environment: {{environment}}
- libraries available in the project: {{libraries}}
- local modules and packages the target imports (mock_path is relative to the test file): {{neighbors}}
- exported symbols: {{exports}}

Rules:
1. Test only the exported symbols. Write 3 to 8 focused tests covering normal, edge and error cases.
2. Every database driver, ORM model, HTTP client, fetch call, timer or filesystem dependency MUST be mocked ({{mock_api}}). Tests must never touch a network, a database or the disk.
3. Mock local modules using the mock_path values above.
4. For React code: if @testing-library/react is listed use it, otherwise use createRoot from react-dom/client with act from react.
5. For vitest import describe, it, expect and vi from 'vitest'. For jest use the globals without importing them.
6. Return the COMPLETE file in tests[0].code: no markdown fences, no explanations.
7. Skip any symbol you cannot test reliably.

SOURCE:
```
{{source}}
```