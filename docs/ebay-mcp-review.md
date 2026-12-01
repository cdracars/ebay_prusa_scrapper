# eBay MCP acquisition review

Reviewed December 1, 2026 for Cody's Prusa saved-file market-analysis tool.
Primary documentation and pinned source were inspected. No third-party package
was installed or executed, and no eBay credentials or accounts were created.
A delegated Claude research run stopped at its provider quota; the parent
completed this review directly.

## Result

**Pipeworx is the strongest immediate lead for acquiring a small sample without
our own eBay developer key.** Its documented HTTP tool endpoint returned three
records for `Prusa MK4S`, and the existing local importer accepted the normalized
sample. This establishes one successful acquisition/import, not dependable
scheduled collection or an installed MCP connection.

## Candidates

| Project | Acquisition and setup | Assessment for this project |
| --- | --- | --- |
| [Pipeworx](https://github.com/pipeworx-io/mcp-ebay/tree/f173109fb1b3078c9716479e9e3447ddae424129) | Hosted Browse/Taxonomy gateway. Local npm package relays calls to that service. Discovery says the provider supplies the upstream key. | One anonymous public search succeeded here. Best candidate for a bounded next integration; introduces a third-party dependency and usage limits. |
| [Official eBay MCP](https://github.com/eBay/npm-public-api-mcp/tree/4baa7051a5f98c8c8a310d681f4cbec269387157) | API discovery/invocation, requiring application Client ID and Secret. | Prefer an official client if Cody later chooses his own developer account. Does not remove the current credential prerequisite. |
| [cunicopia-dev/ebay-mcp](https://github.com/cunicopia-dev/ebay-mcp/tree/e2a455626c2e149b9e21b588e193a35860a4e9d4) | Three read-only Browse tools, including price aggregation; own keyset. | Useful small reference, but its aggregate is a capped search sample, not sold-price evidence. Retain our local analysis semantics. |
| [jnslmk/ebay-mcp](https://github.com/jnslmk/ebay-mcp/tree/ebb3254fa9d604b5a8ec96a0541479fc2978f392) | Browse API with HTTP transport; own credentials, default DE marketplace and sandbox. | Hosting/container option, not a separate data source. Configure marketplace/environment explicitly if adopted. |
| [capitansuat/ebay-browse-mcp](https://github.com/capitansuat/ebay-browse-mcp/tree/209fe87589bfb5c55cd04f99215c3152a483de35) | Small Browse client; own credentials, default GB marketplace and sandbox. | Simpler API reference; does not solve credential-free acquisition. |
| [markswendsen-code/mcp-ebay](https://github.com/markswendsen-code/mcp-ebay/tree/09cc869b774e14c64709b3a5abdbeb1795e060a5) | Browser-based search and details, plus bid/purchase/account tools. | No developer key on its search path, but it starts its own headless Chromium context. Not evidence that it can read the user's normal Edge session or overcome our observed error page. |
| [MatehElismar/secondhand](https://github.com/MatehElismar/secondhand/tree/aef7786379ed5eff67820a073c011e37ef7d91ba) | Multi-market server; its eBay adapter specifically uses Browse OAuth. | Its browser adapters for other marketplaces do not make its eBay path credential-free. Its eBay test suite uses mocked fetch responses. |
| [zapthedingbat/ebay-search-mcp-server](https://github.com/zapthedingbat/ebay-search-mcp-server/tree/9a10e6eaf992c0b8432d01dfd272d4ceae8c7dda) | Browse wrapper using `ebay-api`; own app/cert credentials, UK-oriented defaults. | Despite the automation name, this is another API route. |

## Findings that affect adoption

The browser-based candidate can reproduce our old false-zero failure:
`searchProducts` suppresses a missing-card timeout, then returns an empty result
array without establishing that eBay returned a valid zero-results page. Its
search output also leaves bids blank. The exposed tool set includes bidding
and checkout, which our analysis task does not need. These are source findings;
the package was not run. [Pinned search implementation](https://github.com/markswendsen-code/mcp-ebay/blob/09cc869b774e14c64709b3a5abdbeb1795e060a5/src/index.ts#L68)

The cunicopia price checker samples at most 50 listings in one search. It
aggregates numeric prices together while selecting the first currency label;
it does not partition by currency or include shipping in that calculation.
That makes it an acquisition/reference candidate, rather than a replacement
for our condition/currency/bid-aware local analysis.
[Pinned aggregation](https://github.com/cunicopia-dev/ebay-mcp/blob/e2a455626c2e149b9e21b588e193a35860a4e9d4/src/ebay_mcp/server.py#L221)

Pipeworx's npm library is a relay, not an offline/local collector. Its README
advertises anonymous trial calls with a daily cap; live discovery reports
platform-provided upstream credentials, a priced tool, and no recent synthetic
reliability measurements. Treat limits/pricing as provider-controlled and
recheck before automation. Hosted and local-bridge tool discovery may expose
different breadth; inspect and allowlist tools if connecting it.
[README](https://github.com/pipeworx-io/mcp-ebay/blob/f173109fb1b3078c9716479e9e3447ddae424129/README.md),
[relay](https://github.com/pipeworx-io/mcp-ebay/blob/f173109fb1b3078c9716479e9e3447ddae424129/lib/index.js),
[live discovery](https://gateway.pipeworx.io/v1/tools/ebay_search)

## Bounded live verification

One anonymous GET retrieved the Pipeworx tool schema. One anonymous POST to its
documented `ebay_search` HTTP endpoint used only the public query `Prusa MK4S`
and a limit of three. It returned HTTP 200 and three listing records. No API key,
personal account, private file, browser cookie or paid account was supplied.
No repeated queries, purchases or subscriptions were made.

The provider reported 121 matches, but only three records were requested. Two
were MK3-family printers, so query relevance needs independent model filtering.
Neither the reported total nor a successful response proves a complete market
or current item availability. Provider caching and underlying update times are
unknown; our sample timestamp records receipt of the response.

The three fixed-price records were normalized into the existing saved JSON
format: numeric legacy ID from the REST ID, explicit currency, asking-price
kind and unknown shipping. Import into a separate probe database retained all
three with zero row issues. No importer or network-collector code was changed.

Private local evidence is under `%LOCALAPPDATA%\PrusaMarket`:

- `captures/pipeworx-prusa-probe-20261201.json`: provider response and query.
- `captures/pipeworx-prusa-sample-20261201.json`: normalized import sample.
- `pipeworx-probe.sqlite3`: independent probe database.
- `pipeworx-probe-report.html`: local report, with separate models/conditions.

No sold-price claims are supported by this probe. MCP initialization, tool
allowlisting, sustained quotas, repeatability and scheduled operation remain
unverified. Nothing was installed or configured as an MCP connection.

## Higher recurring free allowances — December 1 follow-up

**Wield is the next keyless candidate.** Its published pricing offers 60
anonymous hosted reads per hour per network, and unmetered local runs through
its browser extension and MCP server. The $1 sign-up credit is one-time and
is not the basis of those recurring free options. Local runs have no Wield
service charge; that does not guarantee unlimited site access or successful
eBay requests. [Pricing](https://wield.run/pricing),
[eBay recipe and route documentation](https://wield.run/mcp/ebay)

One anonymous POST to the documented hosted run endpoint, using the US search
recipe with `Prusa MK4S` and fixed-price filtering, returned HTTP 200, `ok: true`
and listing records, including shipping and condition fields. The complete
response and receipt timestamp are saved privately as
`%LOCALAPPDATA%\PrusaMarket\captures\wield-prusa-probe-20261201.json`. No key,
account, package installation, browser extension or recurring collection was
configured. This tests one hosted HTTP run, not the local extension or an MCP
client connection. The provider's reported total and sold counters are not
independently verified market or transaction evidence. Range prices must not
be silently reduced to their minimum if adapted for our importer.

**Direct eBay has a larger published free quota:** 5,000 Browse API calls per
day. Membership and the access tier are free, but require a developer account
and app keys. Correction to the earlier broad approval discussion: eBay's
partner questionnaire explicitly names Browse among APIs not requiring
additional approval. Account/key activation still needs to be verified during
setup; this review created no account or key.
[Call limits](https://developer.ebay.com/develop/api/buy/api_call_limits),
[free registration tier](https://developer.ebay.com/signin?tab=register),
[Browse approval exception](https://ebaypartnernetwork.ebay.com/page/developer-questionnaire)

For comparison, Pipeworx publishes 50 anonymous calls/day or 200/day with its
free account. SteadyAPI lists 500 requests/month, so its free volume is lower
than Pipeworx's registered daily allowance. These are service quotas, not
guarantees of returned records or distinct listings.
[Pipeworx pricing](https://pipeworx.io/pricing/),
[SteadyAPI pricing](https://steadyapi.com/pages/pricing)

Recommendation for Cody's no-developer-key preference: qualify Wield's hosted
free route, then inspect/test its local browser route if needed. Keep imports
and analysis local and retain explicit failure, source-time and quota handling.
