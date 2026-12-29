"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  computeProject,
  computeWorkspace,
  pickActiveFolder,
  projectFromWorkspaceFile,
} = require("../out/logic.js");

const folders = [
  { name: "alpha", fsPath: "C:\\work\\alpha" },
  { name: "beta", fsPath: "C:\\work\\beta" },
];

test("single folder project and workspace path", () => {
  const one = [{ name: "DevTracker", fsPath: "C:\\Users\\borde\\DevTracker" }];
  assert.equal(computeProject(one, null, null), "DevTracker");
  assert.equal(computeWorkspace(one, null, null), "C:\\Users\\borde\\DevTracker");
});

test("multi-root picks folder owning active file, else first folder", () => {
  assert.equal(computeProject(folders, "C:\\work\\beta\\src\\main.py", null), "beta");
  assert.equal(computeWorkspace(folders, "c:/work/BETA/src/main.py", null), "C:\\work\\beta");
  assert.equal(computeProject(folders, null, null), "alpha");
  assert.equal(computeProject(folders, "C:\\elsewhere\\file.py", null), "alpha");
});

test("nested folders pick longest matching path prefix", () => {
  const nested = [
    { name: "outer", fsPath: "C:\\work\\outer" },
    { name: "inner", fsPath: "C:\\work\\outer\\packages\\inner" },
  ];
  assert.equal(pickActiveFolder(nested, "C:\\work\\outer\\packages\\inner\\index.ts").name, "inner");
  // Must not match partial folder name like outer2
  assert.equal(pickActiveFolder(nested, "C:\\work\\outer2\\file.ts").name, "outer");
});

test("no folder open: .code-workspace name or empty string, never a lone file name", () => {
  assert.equal(computeProject([], "C:\\somewhere\\main.py", null), "");
  assert.equal(computeWorkspace([], "C:\\somewhere\\main.py", null), "");
  assert.equal(
    projectFromWorkspaceFile("C:\\work\\my-team.code-workspace"),
    "my-team"
  );
  assert.equal(computeProject([], null, "C:\\work\\my-team.code-workspace"), "my-team");
  assert.equal(computeWorkspace([], null, "C:\\work\\my-team.code-workspace"), "C:\\work\\my-team.code-workspace");
});
