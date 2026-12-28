import { afterEach, expect, it, vi } from "vitest";
import { analyzeContract, checkHealth, generateDraft, requestRedline,
  reanalyzeContract, setCloudPrompts } from "./client";

const report = { summary: {}, jurisdiction: "india", stages: { Signing: [], Performance: [], Termination: [] } };
const payload = { ...report, status: "ok", processingMode: "local", cloudAvailable: true,
  draftText: "draft", proposedText: "edit", report, revisedText: "after" };
const request = { jurisdiction: "india", domain: "nda_service", file: new File(["test"], "case.txt") };

afterEach(() => {
  setCloudPrompts(false);
  vi.unstubAllGlobals();
});

it("requires a fresh confirmation for each cloud-bound request", async () => {
  const fetch = vi.fn(async () => ({ ok: true, json: async () => payload }));
  const confirm = vi.fn().mockReturnValueOnce(true).mockReturnValueOnce(false)
    .mockReturnValueOnce(true).mockReturnValueOnce(false);
  vi.stubGlobal("fetch", fetch);
  vi.stubGlobal("confirm", confirm);
  expect(await checkHealth()).toMatchObject({ processingMode: "local", cloudAvailable: true });
  await analyzeContract(request);
  expect(confirm).not.toHaveBeenCalled();
  setCloudPrompts(true);
  await analyzeContract(request);
  await generateDraft(request);
  await requestRedline(request);
  await reanalyzeContract(request);
  expect(confirm).toHaveBeenCalledTimes(4);
  expect(confirm.mock.calls[0][0]).toContain("Google Gemini");
  expect(fetch.mock.calls.map(([, options]) => options.headers?.["X-Docket-Processing"]))
    .toEqual([undefined, undefined, "cloud", undefined, "cloud", undefined]);
});

it("rejects malformed successful responses", async () => {
  vi.stubGlobal("fetch", vi.fn(async () => ({ ok: true, json: async () => ({}) })));
  await expect(analyzeContract(request)).rejects.toThrow(/invalid analysis/);
  await expect(generateDraft(request)).rejects.toThrow(/invalid draft/);
  await expect(requestRedline(request)).rejects.toThrow(/invalid redline/);
  await expect(reanalyzeContract(request)).rejects.toThrow(/invalid re-analysis/);
});
