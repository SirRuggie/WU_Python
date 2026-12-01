import { expect, it } from "vitest";
import { componentsPreview } from "./componentsPreview";
it("adapts the exact Discord V2 renderer payload without inventing message text", () => {
  const components = [
    {
      type: 17,
      accent_color: 16766720,
      components: [
        { type: 10, content: "## War board\nEscaped \\*name\\*" },
        { type: 14, divider: true, spacing: 2 },
        {
          type: 1,
          components: [
            {
              type: 2,
              style: 5,
              label: "Wars",
              url: "https://example.test/wars",
            },
          ],
        },
      ],
    },
  ];
  expect(
    componentsPreview({
      flags: 32768,
      components,
      allowed_mentions: { parse: [] },
      footer: true,
    }),
  ).toEqual(componentsPreview(components));
  expect(componentsPreview(components)[0]).toMatchObject({
    type: "container",
    accent: "#ffd700",
    children: [
      { type: "text", text: "## War board\nEscaped \\*name\\*" },
      { type: "separator", divider: true, spacing: 2 },
      {
        type: "row",
        children: [
          {
            type: "button",
            style: 5,
            label: "Wars",
            url: "https://example.test/wars",
          },
        ],
      },
    ],
  });
});
it("ignores malformed and unsupported components instead of treating them as HTML", () => {
  expect(
    componentsPreview([
      null,
      "bad",
      { type: 10, content: {} },
      { type: 999, content: "<script>" },
    ]),
  ).toEqual([]);
  expect(componentsPreview(null)).toEqual([]);
});

it("resolves only the exact reviewed bundled footer attachment", () => {
  const [part] = componentsPreview([
    {
      type: 12,
      items: [
        {
          media: { url: "attachment://Gold_Footer.png" },
          description: "Gold footer",
        },
        { media: { url: "attachment://unknown.png" } },
        { media: { url: "file:///tmp/Gold_Footer.png" } },
        {
          media: { url: "/assets/untrusted.png" },
          bundledImage: "gold-footer",
        },
      ],
    },
  ]);
  expect(part.items?.[0]).toMatchObject({
    bundledImage: "gold-footer",
    description: "Gold footer",
  });
  expect(part.items?.slice(1).every((item) => !item.bundledImage)).toBe(true);
});
