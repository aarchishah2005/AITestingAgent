Some generated tests failed. For EACH failing test decide who is at fault.

- app_bug: the application code is wrong (crashes on valid input, wrong result against its obvious intent, unhandled error, missing validation, logic error).
- bad_test: the test is wrong (wrong expectation, wrong mock, bad import path, missing setup, unsupported syntax, environment problem, asserting behaviour the code never promised).

Be skeptical: if unsure choose bad_test. Judge only from the code shown.
For app_bug give severity (low, medium, high or critical), line (1-based line in SOURCE, 0 if unknown) and suggested_fix (concrete code change, max 40 words).
For bad_test give a reason. If at least one verdict is bad_test, return in fixed_test_code the COMPLETE corrected test file: fix or remove the bad tests and keep every other test unchanged. Otherwise fixed_test_code is an empty string.
Use the exact failing test names as test_name.

framework: {{framework}}
source file: {{target_path}}
test file: {{test_path}}

SOURCE:
```
{{source}}
```

TEST FILE:
```
{{test_code}}
```

FAILURES (JSON):
{{failures}}