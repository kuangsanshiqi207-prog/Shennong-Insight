// Offline regression for the actual web evidence renderer, including saved turns.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../../web/app.js"), "utf8");
const buttons = [], opened = [];
const subject = {kind: "herb", name: "甘草", id: "licorice"};
const document = {
  createTextNode: text => text,
  createElement() {
    return {
      append() {}, setAttribute() {},
      addEventListener(event, fn) {
        if (this.className === "btn-ghost ev-card-btn") buttons.push([this.textContent, fn]);
      },
    };
  },
};
const context = {
  document, currentThread: () => ({subject, entry: subject.name}),
  openHerb: id => opened.push(id), openFormula: id => opened.push(id),
};
vm.runInNewContext(source.slice(source.indexOf("function evidenceTypeLabel("),
  source.indexOf("function addQaMsg(")), context);
const herb = (name, id) => ({source_type: "KG", title: "中国药典", doc_id: id,
  section: "中国药典2020年版·一部·" + name + "·采收", snippet: "采收记录"});
const first = {refs: [herb("甘草", "licorice")]};
first.cards = context.evidenceCards(first, "甘草", subject);
subject.name = "五味子";
subject.id = "schisandra";
const second = {refs: [herb("五味子", "schisandra")]};
second.cards = context.evidenceCards(second, "五味子", subject);
const legacy = {refs: first.refs};
const compare = {refs: [...first.refs, ...second.refs], comparison: ["甘草", "五味子"]};
const formula = {refs: [{source_type: "KG", title: "测试方", doc_id: "f-1", section: "图谱·方剂条目"}]};
const unknown = {refs: [{source_type: "VECTOR", title: "古籍", section: "卷一"}]};
for (const ev of JSON.parse(JSON.stringify([first, second, legacy, compare, formula, unknown]))) {
  context.renderEvidenceAnswer(document.createElement("div"), "原文[1]", ev);
}
assert.deepEqual(buttons.map(([label]) => label), ["甘草", "五味子", "甘草", "甘草", "五味子", "测试方"]
  .map(name => (name === "测试方" ? "方剂" : "药典") + "卡片 · 查看「" + name + "」"));
for (const [, click] of buttons) click();
assert.deepEqual(opened, ["licorice", "schisandra", "licorice", "licorice", "schisandra", "f-1"]);
console.log("PASS per-turn card labels and click targets");
