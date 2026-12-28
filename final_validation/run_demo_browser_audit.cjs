const { chromium } = require(process.env.DOCKET_PLAYWRIGHT || "playwright");
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");

const root = path.resolve(__dirname, "..");
const output = process.env.DOCKET_UI_RESULTS || path.join(__dirname, "demo_audit_browser.json");
const evidence = path.join(path.dirname(output), "screenshots");
const site = process.env.DOCKET_AUDIT_FRONTEND || "http://127.0.0.1:5173";
const cases = [
  ["India", "nda_service", "01_india_nda_unfavorable.pdf"],
  ["India", "rental_tenancy", "04_india_rental_tenancy.txt"],
  ["United Kingdom", "nda_service", "05_uk_nda_service.txt"],
  ["United Kingdom", "rental_tenancy", "06_uk_rental_tenancy.txt"],
];

async function main() {
  const browser = await chromium.launch({
    executablePath: process.env.DOCKET_CHROME || undefined,
  });
  const context = await browser.newContext({viewport:{width:1440,height:960}, permissions:["clipboard-read","clipboard-write"]});
  await fs.mkdir(evidence, { recursive: true });
  const page = await context.newPage();
  page.setDefaultTimeout(5000);
  const errors = [];
  const rows = [];
  page.on("pageerror", error => errors.push(error.message));
  page.on("console", event => {
    if (event.type() === "error" && !event.text().startsWith("Failed to load resource:")) errors.push(event.text());
  });
  async function test(feature, input, expected, fn) {
    const start = performance.now();
    let trace;
    await context.tracing.start({ screenshots: true, snapshots: true, sources: false });
    try {
      const actual = await fn();
      rows.push({id:"UI-"+String(rows.length+1).padStart(2,"0"), feature, input, expected, actual, status:"PASS"});
    } catch (error) {
      trace = path.join(evidence, "failed-" + (rows.length + 1) + "-" + Date.now() + ".zip");
      rows.push({id:"UI-"+String(rows.length+1).padStart(2,"0"), feature, input, expected, actual:error.message, status:"FAIL"});
    } finally {
      rows.at(-1).durationMs = Math.round(performance.now() - start);
      await context.tracing.stop(trace ? {path:trace} : {});
      await fs.writeFile(output, JSON.stringify(rows, null, 2));
    }
  }
  async function scope(name, domain) {
    await page.getByRole("radio", {name:new RegExp(name)}).first().click();
    await page.locator(".config-rail select").first().selectOption(domain);
  }
  async function submit(name, endpoint) {
    const [res] = await Promise.all([
      page.waitForResponse(r=>r.url().endsWith(endpoint), {timeout:45000}),
      page.getByRole("button",{name,exact:true}).click(),
    ]);
    assert.equal(res.status(),200);
    return res.json();
  }
  try {
    for(const [jur,domain,file] of cases) {
      await test("Review",file,"Counts match API and evidence is jurisdiction scoped",async()=>{
        const started = performance.now();
        await page.goto(site);
        const navigation = Math.round(performance.now() - started);
        await scope(jur,domain);
        await page.locator('input[type=file]').setInputFiles(path.join(root,"demo_contracts",file));
        const report=await submit("Analyze Contract","/api/check");
        await page.locator(".kpi-grid").waitFor();
        assert.equal(await page.locator(".kpi-high .kpi-value").innerText(),String(report.summary.high));
        await page.locator(".extracted-toggle").click();
        assert(await page.locator(".extracted-text-pre").isVisible());
        const iso=jur==="India"?"india":"uk";
        const citations=Object.values(report.stages).flat().map(x=>x.citationId).filter(Boolean);
        assert(citations.length && citations.every(id=>id.startsWith(iso+":")));
        if(file.endsWith(".pdf")) {
          const [download]=await Promise.all([page.waitForEvent("download"),page.getByRole("button",{name:"Export JSON",exact:true}).click()]);
          const exported=JSON.parse(await fs.readFile(await download.path(),"utf8"));
          assert.deepEqual(exported.summary,report.summary);
          await page.pdf({path:path.join(evidence,"demo_audit_print.pdf"),format:"A4",preferCSSPageSize:true,printBackground:true});
          await page.getByRole("radio",{name:/United Kingdom/}).click();
          assert.equal(await page.locator(".kpi-grid").count(),0);
        }
        return {clauses:report.clausesReviewed, cited:citations.length, navigationMs:navigation, state:rows.length ? "warm" : "cold"};
      });
    }
    for(const [jur,domain] of cases) {
      await test("Draft",jur+"/"+domain,"Generated preview, clipboard, TXT and JSON match backend",async()=>{
        await page.goto(site);
        await page.locator("#tab-draft").click();
        await scope(jur,domain);
        await page.getByRole("button",{name:"Generate Draft & Audit",exact:true}).click();
        assert(await page.locator(".field-error").count()>0);
        const fields=await page.locator(".interview-fields input,.interview-fields textarea").all();
        for(const el of fields) {
          const id=await el.getAttribute("id");
          if(await el.getAttribute("type")==="number") continue;
          await el.fill(id.includes("deposit")?"GBP 1500":id.includes("scope")?"Testing software services":"Sample Company "+id.split("-").pop());
        }
        const data=await submit("Generate Draft & Audit","/api/draft");
        await page.getByRole("tab",{name:"Assembled Draft Text"}).click();
        assert.equal(await page.locator(".draft-document-text").innerText(),data.draftText);
        await page.getByRole("button",{name:"Copy Draft",exact:true}).click();
        await page.getByRole("button",{name:"Copied",exact:true}).waitFor();
        assert.equal(await page.evaluate(()=>navigator.clipboard.readText()).then(text=>text.replace(/\r\n/g,"\n")),data.draftText);
        for(const [label,read] of [
          ["Download (.txt)",(raw)=>raw.replace(/^\uFEFF/,"").trim()===data.draftText],
          ["Export JSON",(raw)=>JSON.parse(raw).clausesReviewed===data.report.clausesReviewed],
        ]) {
          const [download]=await Promise.all([page.waitForEvent("download"),page.getByRole("button",{name:label,exact:true}).click()]);
          assert(read(await fs.readFile(await download.path(),"utf8")));
        }
        await page.getByRole("button",{name:"Reset Form",exact:true}).click();
        assert.equal(await page.locator(".draft-results-stack").count(),0);
        return data.report.clausesReviewed+" clauses, exports and reset verified";
      });
    }
    await test("Responsive","390px, 768px and 1440px","Page has no horizontal overflow",async()=>{
      for(const width of [390,768,1440]) {
        await page.setViewportSize({width,height:900});
        await page.goto(site);
        assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      }
      return "All three viewport widths fit";
    });
    await test("Error recovery","Successful HTTP with invalid report, followed by retry","Visible error, then real report",async()=>{
      await page.goto(site);
      await page.locator('input[type=file]').setInputFiles(path.join(root,"demo_contracts","01_india_nda_unfavorable.txt"));
      await page.route("**/api/check",route=>route.fulfill({json:{report:null}}),{times:1});
      await page.getByRole("button",{name:"Analyze Contract",exact:true}).click();
      assert.match(await page.locator(".error-banner").innerText(),/invalid analysis/);
      await submit("Analyze Contract","/api/check");
      await page.locator(".kpi-grid").waitFor();
      return "Invalid response rejected, retry passed";
    });
    await test("Local review and editing", cases[0][2], "Role, cancel, retry, highlight, graph, evidence and tracked edits", async()=>{
      await page.goto(site);
      await page.getByText("Local-only processing", {exact:true}).waitFor();
      await scope("India","nda_service");
      const role = page.getByRole("radio",{name:/Receiving Party/});
      await role.click();
      assert.equal(await role.getAttribute("aria-checked"), "true");
      await page.locator("input[type=file]").setInputFiles(path.join(root,"demo_contracts",cases[0][2]));
      const button = name => page.getByRole("button", {name, exact:true}).first();
      let release;
      const held = new Promise(resolve => { release = resolve; });
      await page.route("**/api/check",async route=>{
        await held;
        await route.abort().catch(()=>{});
      },{times:1});
      try {
        await button("Analyze Contract").click();
        await button("Cancel").click();
        assert.match(await page.locator(".error-banner").innerText(), /cancelled/i);
      } finally {
        release();
      }
      const report = await submit("Analyze Contract","/api/check");
      assert.equal(report.partyRole, "receiving_party");
      const high = page.locator(".severity-filters button").filter({hasText:"High"});
      await high.click();
      assert.equal(await high.getAttribute("aria-pressed"), "true");
      assert.equal(await page.getByRole("button",{name:"Suggest Redline"}).count(),report.summary.high);
      await button("Locate in Contract").click();
      await page.locator(".scv-span.is-selected").first().waitFor();
      await page.locator(".citation-toggle").first().click();
      assert((await page.locator(".citation-quote:visible").first().innerText()).length>0);
      await button("Trace in Graph").click();
      await page.locator(".react-flow__node").first().click();
      await page.locator(".kg-inspector").waitFor();
      await page.getByRole("tab",{name:/Findings/}).click();
      await button("Suggest Redline").click();
      await button("Accept Revision").click();
      await page.locator(".redline-bar").waitFor();
      await button("Reject / Revert").click();
      assert.equal(await page.locator(".redline-bar").count(),0);
      await button("Accept Revision").click();
      const [doc] = await Promise.all([
        page.waitForEvent("download"), button("Export Tracked .docx").click()
      ]);
      const bytes=await fs.readFile(await doc.path());
      assert.equal(bytes.subarray(0,2).toString(),"PK");
      const result = await submit("Re-Analyze Accepted Edits","/api/reanalyze");
      assert.notEqual(result.revisedText,report.extractedText);
      await page.locator(".delta-strip").waitFor();
      return "Local policy and full edit cycle verified";
    });
    await test("Console","All browser scenarios","No unexpected errors",async()=>{
      assert.deepEqual(errors,[]);
      return "No unexpected console errors or JavaScript exceptions";
    });
  } finally {
    await fs.writeFile(output,JSON.stringify(rows,null,2));
    await browser.close();
  }
  console.log(rows.map(row=>row.id+" "+row.status+" "+row.actual).join("\n"));
  process.exitCode = rows.some(row=>row.status==="FAIL") ? 1 : 0;
}

main().catch(error=>{console.error(error);process.exitCode=1;});
