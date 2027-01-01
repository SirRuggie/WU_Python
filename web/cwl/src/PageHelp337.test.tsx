// @vitest-environment happy-dom
import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { readFileSync } from "node:fs";
import ts from "typescript";
import { afterEach, expect, it } from "vitest";
import HelpButton from "./HelpButton";
import CwlPageHeader from "./CwlPageHeader";

const files = [
  "ModerationWorkspace.tsx",
  "TodoWorkspace.tsx",
  "SeasonsPage.tsx",
  "TicketBrowser.tsx",
  "TicketConversation.tsx",
  "MemberAssignments.tsx",
  "DashboardHome.tsx",
  "TextCommands.tsx",
  "DashboardSearch.tsx",
  "BaseBank.tsx",
  "DashboardIssues.tsx",
  "AccessSettings.tsx",
  "ExportWorkspace.tsx",
  "PublicationWorkspace.tsx",
  "CommandImageLibrary.tsx",
  "activity/WarsWorkspace.tsx",
  "activity/EventsWorkspace.tsx",
  "SignupPage.tsx",
  "StaffOverview.tsx",
  "ClanManagement.tsx",
  "ClanHistory.tsx",
  "clanLogs/ClanLogs.tsx",
  "worldClocks/WorldClocksWorkspace.tsx",
  "ServerManagement.tsx",
  "App.tsx",
];
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true });
afterEach(() => {
  document.body.innerHTML = "";
});

function declaredHelp(file: string, step: "review" | "announce") {
  const source = ts.createSourceFile(
    file,
    readFileSync("src/" + file, "utf8"),
    ts.ScriptTarget.Latest,
    true,
    ts.ScriptKind.TSX,
  );
  let expression: string | undefined;
  const visit = (node: ts.Node) => {
    if (
      ts.isJsxElement(node) &&
      node.openingElement.tagName.getText(source) === "HelpButton"
    ) {
      const title = node.openingElement.attributes.properties.find(
        (attribute) =>
          ts.isJsxAttribute(attribute) &&
          attribute.name.getText(source) === "title",
      );
      if (title && ts.isJsxAttribute(title) && title.initializer) {
        const initializer = title.initializer;
        const aboutTitle = (node: ts.Node) =>
          ts.isStringLiteral(node) && node.text.startsWith("About ");
        const stepTitle =
          ts.isJsxExpression(initializer) &&
          initializer.expression &&
          ts.isConditionalExpression(initializer.expression) &&
          aboutTitle(initializer.expression.whenTrue) &&
          aboutTitle(initializer.expression.whenFalse);
        if (aboutTitle(initializer) || stepTitle)
          expression ??= node.getText(source);
      }
    }
    ts.forEachChild(node, visit);
  };
  visit(source);
  expect(expression, file).toBeTruthy();
  const program = ts.transpileModule("const help = (" + expression + ");", {
    compilerOptions: { jsx: ts.JsxEmit.React, target: ts.ScriptTarget.ES2022 },
  }).outputText;
  return new Function(
    "React",
    "HelpButton",
    "step",
    program + "\nreturn help;",
  )(React, HelpButton, step) as React.ReactNode;
}

const helpCases = files.flatMap((file) =>
  (file === "PublicationWorkspace.tsx"
    ? (["review", "announce"] as const)
    : (["review"] as const)
  ).map((step) => ({ file, step })),
);
it.each(helpCases)(
  "opens and dismisses the declared help for $file ($step) with focus restoration",
  async ({ file, step }) => {
    const help = declaredHelp(file, step);
    const host = document.createElement("div");
    document.body.append(host);
    const root = createRoot(host);
    try {
      await act(async () =>
        root.render(
          <CwlPageHeader title={<h1>Fixture page</h1>} help={help} />,
        ),
      );
      const trigger = host.querySelector<HTMLButtonElement>(
        ".cwl-page-header-title .page-help-trigger",
      )!;
      expect(trigger).toBeTruthy();
      if (file === "PublicationWorkspace.tsx")
        expect(trigger.getAttribute("aria-label")).toBe(
          step === "announce" ? "About Announcements" : "About Finalize roster",
        );
      trigger.getClientRects = () =>
        [{ width: 44, height: 44 }] as unknown as DOMRectList;
      trigger.focus();
      await act(async () => trigger.click());
      const dialog = document.querySelector<HTMLDialogElement>(
        "dialog.action-panel",
      )!;
      expect(dialog).toBeTruthy();
      const paragraphs = dialog.querySelectorAll("p");
      if (file === "PublicationWorkspace.tsx") {
        const helpText = Array.from(paragraphs, (paragraph) =>
          paragraph.textContent?.replace(/\s+/g, " ").trim(),
        ).join(" ");
        if (step === "announce") {
          expect(helpText).toContain(
            "Review each pool’s saved destination and message before sending its announcement.",
          );
          expect(helpText).toContain(
            "Check posting status here after sending.",
          );
          expect(helpText).not.toContain(
            "Check assignments and blocking issues.",
          );
          expect(helpText).not.toContain(
            "Confirm publication when the roster is ready.",
          );
        } else {
          expect(helpText).toContain(
            "Review Check assignments and blocking issues.",
          );
          expect(helpText).toContain(
            "Publish Confirm publication when the roster is ready.",
          );
          expect(helpText).not.toContain("saved destination");
          expect(helpText).not.toContain("Check posting status");
          expect(helpText).not.toContain("announcement");
        }
      } else {
        expect(paragraphs.length).toBeGreaterThanOrEqual(3);
        expect(paragraphs.length).toBeLessThanOrEqual(5);
      }
      expect(dialog.textContent).not.toMatch(
        /\bthe bot\b|\bchoose\b|\bpick\b|\bclick\b|\btap\b/i,
      );
      await act(async () =>
        dialog.dispatchEvent(new Event("cancel", { cancelable: true })),
      );
      expect(document.querySelector("dialog.action-panel")).toBeNull();
      await act(
        async () =>
          new Promise<void>((resolve) =>
            requestAnimationFrame(() => resolve()),
          ),
      );
      expect(document.activeElement).toBe(trigger);
    } finally {
      await act(async () => root.unmount());
    }
  },
);
