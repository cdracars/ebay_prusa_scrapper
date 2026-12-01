# Preserve snapshots when collection fails

The scraper previously logged HTTP errors and returned no listings. Its command
then saved an empty result and exited successfully, allowing the daily workflow
to commit that result and dispatch a dashboard update. An unavailable source
therefore looked like a market with no listings.

The command now publishes only after every configured query and each page
identified within its existing page cap has been collected and validated.
HTTP 401/403 stops immediately. Other failed requests, unrecognized response
pages and invalid required listing fields withhold publication. A later query
or page failure also withholds the entire snapshot. The process exits with code
1, so the existing workflow skips its later commit and dispatch steps.

An explicit first-page search count of zero remains a valid empty result when
there are no conflicting listing cards. No source-access workaround or new
collection schedule is included. Validation still depends on the existing
listing selectors and pagination parser; this is not proof of complete market
coverage or current eBay markup compatibility. Snapshot file writes themselves
are not made transactional by this change.

## Offline verification

Base: `da0db9c55f2b75be52b5be6c87c2dfcfe67772cc`. The eight synthetic tests supplied
in Veil's handoff all fail against that base and pass with its publication guard.
Independent T3 replay on December 1, 2026 used Python 3.10.20 on Windows,
requests 2.32.3 and beautifulsoup4 4.13.3. Failure cases compare the bytes of
current, historical and metadata files before and after collection. A ninth
test checks that the actual command entry point raises SystemExit(1) on a
denial before calling the writer. The daily workflow now runs the offline suite
before collection. A GitHub-hosted Linux run has not been observed locally.

From the repository root, with the normal project dependencies installed:

```powershell
$env:PYTHONPATH = "src;src/ebay_prusa_scrapper"
python -m unittest discover -s tests -p 'test_*.py' -v
```

The two import roots preserve the project's existing package layout. On Linux,
use `src:src/ebay_prusa_scrapper` instead. Tests mock requests and write synthetic
snapshots in temporary directories; they make no eBay requests.

## Live evidence and remaining work

Veil's handoff points to the denied production run:
https://github.com/cdracars/ebay_prusa_scrapper/actions/runs/46558241597/job/142338678286.
No production run was triggered during the independent verification.

A single T3 shared-browser navigation to
https://www.ebay.com/itm/820394366257 at approximately 14:34 UTC on December 1,
2026 returned `Error Page | eBay` and “Something went wrong on our end.” No
listing controls, ended notice, asking price, shipping or sale evidence appeared.
Availability remains unknown. The preview reported `visible=false` despite an
`open=true` request, and this was not verified normal interactive Edge. The
handoff's Edge acceptance check remains incomplete. No retry or HTML fixture
was taken from the error page.

The dashboard still needs an explicit stale/unavailable state instead of treating
the last retained snapshot as fresh. Historical asking-price observations must
remain distinguished from confirmed sales. Restoring source access, promoting
archive data, merging this branch and deploying are separate from this guard.
