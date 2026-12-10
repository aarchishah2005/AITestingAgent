"""Recorded tool outputs used as parser fixtures."""

ESLINT_JSON = """[
 {"filePath":"/work/frontend/src/App.jsx","messages":[
   {"ruleId":"no-undef","severity":2,"message":"'foo' is not defined.","line":10,"column":5},
   {"ruleId":"no-empty","severity":1,"message":"Empty block statement.","line":20,"column":3}]},
 {"filePath":"/work/backend/server.js","messages":[
   {"ruleId":null,"fatal":true,"severity":2,"message":"Parsing error: Unexpected token )","line":4,"column":9}]},
 {"filePath":"/work/backend/.uml-eslint.config.mjs","messages":[
   {"ruleId":"no-empty","severity":1,"message":"ours","line":1,"column":1}]},
 {"filePath":"/work/backend/clean.js","messages":[]}
]"""

TSC_OUT = """src/App.tsx(12,7): error TS2322: Type 'string' is not assignable to type 'number'.
  The expected type comes from property 'count'.
src/api.ts(3,21): error TS2307: Cannot find module 'axios' or its corresponding type declarations.
src/bad.ts(1,9): error TS1005: ';' expected.
"""

NPM_AUDIT_JSON = """{"auditReportVersion":2,"vulnerabilities":{
 "lodash":{"name":"lodash","severity":"high","isDirect":true,"via":[{"source":1,"name":"lodash","title":"Command Injection in lodash","url":"https://github.com/advisories/GHSA-35jh-r3h4-6jhm","severity":"high","range":"<4.17.21"}],"effects":[],"range":"<4.17.21","nodes":["node_modules/lodash"],"fixAvailable":{"name":"lodash","version":"4.17.21","isSemVerMajor":false}},
 "express":{"name":"express","severity":"moderate","isDirect":true,"via":["qs"],"effects":[],"range":"<=4.17.2","nodes":["node_modules/express"],"fixAvailable":true},
 "minimist":{"name":"minimist","severity":"critical","isDirect":false,"via":[{"source":2,"name":"minimist","title":"Prototype Pollution in minimist","url":"https://github.com/advisories/GHSA-xvch-5gv4-984h","severity":"critical","range":"<1.2.6"}],"effects":[],"range":"<1.2.6","nodes":["node_modules/minimist"],"fixAvailable":false}
},"metadata":{"vulnerabilities":{"total":3}}}"""

EMPTY_AUDIT_JSON = '{"auditReportVersion":2,"vulnerabilities":{}}'

JEST_JSON = """noise before
<<UML_RESULTS>>
{"numTotalTests":3,"testResults":[
 {"name":"/work/backend/__uml_tests__/services_userService.test.js","status":"failed","message":"","assertionResults":[
   {"fullName":"findUsers returns rows","title":"returns rows","status":"passed","failureMessages":[]},
   {"fullName":"removeUser rejects a bad id","title":"rejects a bad id","status":"failed","failureMessages":["\\u001b[31mError: expect(received).rejects.toThrow()\\u001b[39m\\nReceived promise resolved instead of rejected"]},
   {"fullName":"findUsers is pending","title":"pending","status":"pending","failureMessages":[]}]},
 {"name":"/work/backend/__uml_tests__/controllers_userController.test.js","status":"failed","message":"Cannot find module '../controllers/usrController'","assertionResults":[]}
]}"""