import { expect, test } from "./helpers.ts";

test("OPML is reviewed locally, deduplicated, and stays a draft until saved", async ({ page, consoleErrors }) => {
  const requests: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("feed.example") || request.method() === "PUT") requests.push(request.url());
  });
  await page.goto("/settings#sources");
  const sources = page.getByRole("region", { name: "Custom sources" });
  const input = sources.getByLabel("OPML file");
  const upload = async (content: string) => {
    await input.setInputFiles({ name: "subscriptions.opml", mimeType: "text/xml", buffer: Buffer.from(content) });
  };

  await upload('<!DOCTYPE opml SYSTEM "https://feed.example/external"><opml><body/></opml>');
  await expect(sources.getByText(/DTD/)).toBeVisible();
  await upload("<opml><body></opml>");
  await expect(sources.getByText(/valid OPML/)).toBeVisible();
  await upload(`<opml version="2.0"><body>
    <outline text="News">
      <outline type="rss" text="City news" xmlUrl="https://feed.example/city?a=1&amp;b=2"/>
      <outline text="Duplicate" xmlUrl="https://feed.example/city?a=1&amp;b=2#top"/>
      <outline text="City news" xmlUrl="https://feed.example/culture"/>
      <outline text="Local" xmlUrl="http://127.0.0.1/private"/>
      <outline text="Secret" xmlUrl="https://user:pass@feed.example/secret"/>
      <outline text="File" xmlUrl="file:///ignored"/>
      <outline type="include" url="https://feed.example/indirect"/>
    </outline>
  </body></opml>`);
  const review = sources.getByRole("group", { name: "Review feeds" });
  await expect(review.getByRole("checkbox")).toHaveCount(2);
  await expect(review.getByText("https://feed.example/city?a=1&b=2")).toBeVisible();
  await expect(sources.getByRole("button", { name: "Import selected" })).toBeDisabled();
  await review.getByRole("checkbox").first().check();
  await review.getByRole("checkbox").last().check();
  await sources.getByRole("button", { name: "Import selected" }).click();
  await expect(review).toHaveCount(0);
  await expect(sources.getByText("rss · id city-news", { exact: true })).toBeVisible();
  await expect(sources.getByText("rss · id city-news-2", { exact: true })).toBeVisible();
  await expect(sources.getByRole("switch", { name: "This is on my local network" }).last()).not.toBeChecked();
  await expect(sources.getByRole("button", { name: "Save sources" })).toBeEnabled();
  await upload('<opml><body><outline text="City news" xmlUrl="https://feed.example/culture"/></body></opml>');
  await expect(sources.getByText(/No new public feeds/)).toBeVisible();
  await sources.getByRole("button", { name: "Revert" }).click();
  await expect(sources.getByText("rss · id city-news", { exact: true })).toHaveCount(0);
  expect(requests).toEqual([]);
  expect(consoleErrors).toEqual([]);
});
