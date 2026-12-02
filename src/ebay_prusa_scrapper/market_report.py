"""A standalone local HTML report, with no scripts, assets or network requests."""

from html import escape


def render_report(analysis: dict) -> str:
    def text(value: object) -> str:
        return escape("unknown" if value is None else str(value), quote=True)

    def group_rows(rows):
        return "".join(
            "<tr>"
            + "".join(
                "<td>" + text(row[key]) + "</td>"
                for key in (
                    "model",
                    "category",
                    "condition",
                    "currency",
                    "price_kind",
                    "count",
                    "effective_count",
                    "evidence",
                    "minimum",
                    "median",
                    "maximum",
                    "known_shipping",
                    "median_delivered",
                )
            )
            + "</tr>"
            for row in rows
        )

    primary = {"printer", "printer_kit", "printer_bundle"}
    primary_count = sum(row["category"] in primary for row in analysis["items"])
    groups = group_rows(row for row in analysis["groups"] if row["category"] in primary)
    other_groups = group_rows(
        row for row in analysis["groups"] if row["category"] not in primary
    )
    items = "".join(
        "<tr><td><a href='"
        + text(row["link"])
        + "' rel='noreferrer'>"
        + text(row["item_id"])
        + "</a></td>"
        + "".join(
            "<td>" + text(row[key]) + "</td>"
            for key in (
                "title",
                "model",
                "category",
                "currency",
                "price",
                "shipping",
                "price_kind",
                "observed_at",
                "time_basis",
                "recency_weight",
                "source",
            )
        )
        + "</tr>"
        for row in analysis["items"]
    )
    provenance = "".join(
        "<tr><td>"
        + text(row["source"])
        + "</td><td>"
        + text(row["count"])
        + "</td><td>"
        + text(len(row["issues"]))
        + "</td><td>"
        + "<br>".join(text(issue) for issue in row["issues"])
        + "</td></tr>"
        for row in analysis["import_records"]
    )
    return (
        """<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Prusa local market analysis</title><style>
body{font:15px system-ui,sans-serif;color:#1b2838;background:#f7f8fa;margin:32px}
h1{font-size:28px}h2{margin-top:32px}p{max-width:1000px;line-height:1.55}
.stats{display:flex;gap:24px;flex-wrap:wrap}.stats div{background:white;padding:16px 24px;border:1px solid #d8dfe7;border-radius:8px}
.stats strong{display:block;font-size:28px}.scroll{overflow:auto;max-height:65vh;background:white}
table{border-collapse:collapse;width:100%;font-size:13px}th,td{text-align:left;padding:10px;border-bottom:1px solid #e2e7ee;vertical-align:top}
th{position:sticky;top:0;background:#e8edf4;white-space:nowrap}a{color:#1256a0}.muted{color:#566678}
</style><h1>Prusa local market analysis</h1><p>Saved listing observations on this computer.</p>
<div class="stats"><div><strong>"""
        + text(primary_count)
        + "</strong>printer / kit / bundle candidates</div><div><strong>"
        + text(analysis["imports"])
        + "</strong>imported files</div><div><strong>"
        + text(analysis["observations"])
        + "</strong>stored observations</div><div><strong>"
        + text(analysis["distinct_items"])
        + "</strong>distinct eBay items</div><div><strong>"
        + text(analysis["import_issues"])
        + "</strong>import issues</div></div><p>"
        + text(analysis["note"])
        + "</p><p class='muted'>Observation range: "
        + text(analysis["first_observation"])
        + " to "
        + text(analysis["last_observation"])
        + ". Generated: "
        + text(analysis["generated_at"])
        + "</p>"
        + """
<h2>Prusa printers, complete kits and bundles</h2><p>All model families are eligible, including older printers. One latest observation per item. Medians are weighted by observation age: weight halves every seven days, to a minimum of 0.1%; unknown or future capture dates also receive 0.1%. Effective items sum these weights. Groups without reliable observations in the last 28 days are labelled old or uncertain. Counts and min/max ranges retain all history. Title-based model and category are inferred; a kit label does not verify completeness. Conditions remain as recorded; groups are not currency-converted. Small samples are not valuations. Delivered medians use the same weights and only known shipping, excluding tax and fees.</p>
<div class="scroll"><table><thead><tr><th>Model</th><th>Category</th><th>Condition</th><th>Currency</th><th>Price kind</th><th>Items</th><th>Effective items</th><th>Evidence</th><th>Min</th><th>Weighted median</th><th>Max</th><th>Known shipping</th><th>Weighted delivered median</th></tr></thead><tbody>"""
        + groups
        + """</tbody></table></div><details><summary>Parts, upgrades and unclassified listings (separate from printer comparisons)</summary>
<div class="scroll"><table><thead><tr><th>Model</th><th>Category</th><th>Condition</th><th>Currency</th><th>Price kind</th><th>Items</th><th>Effective items</th><th>Evidence</th><th>Min</th><th>Weighted median</th><th>Max</th><th>Known shipping</th><th>Weighted delivered median</th></tr></thead><tbody>"""
        + other_groups
        + """</tbody></table></div></details>
<h2>Latest known observations</h2><p>Links open eBay only when you select them. This report does not check availability.</p>
<div class="scroll"><table><thead><tr><th>Item</th><th>Title</th><th>Model</th><th>Category</th><th>Currency</th><th>Price</th><th>Shipping</th><th>Price kind</th><th>Observed</th><th>Time basis</th><th>Recency weight</th><th>Source file</th></tr></thead><tbody>"""
        + items
        + "</tbody></table></div><h2>Import provenance and quality</h2>"
        + "<p>Identical item rows within a file collapse to one observation. Conflicting duplicate IDs are excluded entirely from that file. Rejected rows and conflicts are listed below.</p>"
        + "<div class='scroll'><table><thead><tr><th>Source</th><th>Retained observations</th><th>Issues</th><th>Details</th></tr></thead><tbody>"
        + provenance
        + "</tbody></table></div></html>"
    )
