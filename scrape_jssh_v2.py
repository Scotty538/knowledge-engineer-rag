import os
import re
import time
from collections import deque
from urllib.parse import urljoin, urlparse, urldefrag

import requests
from bs4 import BeautifulSoup


# ============================================================
# CONFIGURATION
# ============================================================

START_URL = "https://map.workandincome.govt.nz/map/index.html"

BASE_DOMAIN = "map.workandincome.govt.nz"
BASE_PATH = "/map/"

OUTPUT_DIR = "docs/map"

# None = crawl everything allowed by the rules below

MAX_PAGES = None



# TESTING UPDATED SCRAPER ON SELECTED PAGES
#
# START_URL = (
#      "https://map.workandincome.govt.nz/map/deskfile/"
#      "main-benefits-rates/"
#      "jobseeker-support-student-hardship-current.html"
# )
#
# BASE_DOMAIN = "map.workandincome.govt.nz"
# BASE_PATH = "/map/"
#
# OUTPUT_DIR = "docs/test_employment_transition_assistance"
#
# MAX_PAGES = 1



REQUEST_DELAY = 0.2

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/150.0 Safari/537.36"
)


# ============================================================
# EXCLUSIONS
# ============================================================

# Entire URL subtrees to exclude

EXCLUDED_PATHS = [
    "/map/deskfile/historical-rates/",
    "/map/definitions/"
]



# Excluding pages whose filename ends in a date / date-like number.
#
# Examples excluded:
#   03.html
#   page-03.html
#   page-2025.html
#   at-1-april-2025.html
#   at-1-april-2025-03.html
#

DATE_SUFFIX_PATTERN = re.compile(
    r"("
    r"^\d{1,2}$"                    # 03
    r"|"
    r"(?:^|-)\d{1,2}$"              # -03
    r"|"
    r"(?:^|-)\d{4}$"                # -2025
    r"|"
    r"(?:^|-)\d{1,2}-"
    r"(january|february|march|april|may|june|"
    r"july|august|september|october|november|december)"
    r"-\d{4}$"                      # -1-april-2025
    r"|"
    r"(?:^|-)"
    r"(january|february|march|april|may|june|"
    r"july|august|september|october|november|december)"
    r"-\d{4}$"                      # -april-2025
    r")",
    re.IGNORECASE,
)


# Headings matching one of these will act as a cutoff.
#
# Everything BELOW the heading will be ignored:
#   - for content extraction
#   - for link discovery
#
PREVIOUS_RATES_PATTERN = re.compile(
    r"^\s*previous\s+rates?\s*$",
    re.IGNORECASE,
)


# ============================================================
# HTTP SESSION
# ============================================================

session = requests.Session()
session.headers.update({
    "User-Agent": USER_AGENT
})


# ============================================================
# GET PAGE
# ============================================================

def get_page(url):
    try:
        response = session.get(
            url,
            timeout=30
        )

        response.raise_for_status()

        content_type = response.headers.get(
            "Content-Type",
            ""
        ).lower()

        if "text/html" not in content_type:
            return None

        return response.text

    except requests.RequestException as e:
        print(f"FAILED: {url}")
        print(f"       {e}")
        return None


# ============================================================
# NORMALISE URL
# ============================================================

def normalise_url(url, current_url=None):

    if current_url:
        url = urljoin(current_url, url)

    # Remove #fragment
    url, _ = urldefrag(url)

    parsed = urlparse(url)

    # Only HTTP/HTTPS
    if parsed.scheme not in ("http", "https"):
        return None

    # Normalise domain
    if parsed.netloc.lower() != BASE_DOMAIN:
        return None

    # Remove trailing slash except root
    path = parsed.path

    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    return parsed._replace(
        netloc=BASE_DOMAIN,
        path=path
    ).geturl()


# ============================================================
# CHECK URL IS WITHIN MAP
# ============================================================

def is_map_url(url):

    parsed = urlparse(url)

    if parsed.netloc.lower() != BASE_DOMAIN:
        return False

    if not parsed.path.startswith(BASE_PATH):
        return False

    return True


# ============================================================
# CHECK WHETHER URL SHOULD BE EXCLUDED
# ============================================================

def should_exclude_url(url):

    parsed = urlparse(url)
    path = parsed.path.lower()

    # --------------------------------------------------------
    # Excluded directory trees
    # --------------------------------------------------------

    for excluded_path in EXCLUDED_PATHS:

        if path.startswith(excluded_path.lower()):
            return True


    # --------------------------------------------------------
    # Date-ending filenames
    # --------------------------------------------------------

    filename = os.path.basename(path)

    # Remove .html / .htm
    filename_without_extension = re.sub(
        r"\.(html?|xhtml)$",
        "",
        filename,
        flags=re.IGNORECASE
    )

    if DATE_SUFFIX_PATTERN.search(filename_without_extension):
        return True


    return False


# ============================================================
# DETECT "PREVIOUS RATES" HEADING
# ============================================================

def is_previous_rates_heading(element):

    if not element.name:
        return False

    if element.name not in ["h1", "h2", "h3", "h4", "h5", "h6"]:
        return False

    text = element.get_text(
        " ",
        strip=True
    )

    return bool(
        PREVIOUS_RATES_PATTERN.match(text)
    )


# ============================================================
# FIND MAIN CONTENT
# ============================================================

def find_main_content(soup):

    # Try common main-content containers first

    for selector in [
        "main",
        "#main-content",
        ".main-content",
        "#content",
        ".content",
        "article",
    ]:

        element = soup.select_one(selector)

        if element:
            return element

    # Fall back to body

    return soup.body or soup


# ============================================================
# HTML TABLES -> MARKDOWN
# ============================================================

def cell_text(cell):
    """Extract readable text, including line breaks, without table pipes."""
    # Avoid pulling any nested table into its parent's cell text.
    fragment = BeautifulSoup(str(cell), "html.parser")
    for nested in fragment.find_all("table"):
        nested.decompose()
    for br in fragment.find_all("br"):
        br.replace_with(" ")
    text = fragment.get_text(" ", strip=True)
    text = re.sub(r"\s+", " ", text).strip()
    return text.replace("|", r"\|")


def table_to_markdown(table):
    """Convert an HTML table, preserving row/col spans and numeric columns."""
    trs = [tr for tr in table.find_all("tr")
           if tr.find_parent("table") is table]
    if not trs:
        return []

    grid = []
    # Coordinates already covered by cells spanning into later rows.
    occupied = {}
    for row_idx, tr in enumerate(trs):
        row = {}
        cells = [cell for cell in tr.find_all(["th", "td"])
                 if cell.find_parent("tr") is tr]
        col_idx = 0
        for cell in cells:
            while (row_idx, col_idx) in occupied or col_idx in row:
                col_idx += 1
            value = cell_text(cell)
            try:
                colspan = max(1, int(cell.get("colspan", 1)))
                rowspan = max(1, int(cell.get("rowspan", 1)))
            except (ValueError, TypeError):
                colspan = rowspan = 1
            for c in range(col_idx, col_idx + colspan):
                row[c] = value if c == col_idx else ""
                for r in range(row_idx + 1, row_idx + rowspan):
                    occupied[(r, c)] = value if c == col_idx else ""
            col_idx += colspan
        for (r, c), value in occupied.items():
            if r == row_idx:
                row[c] = value
        grid.append(row)

    width = max((max(row) + 1 for row in grid if row), default=0)
    if not width:
        return []
    rows = [[row.get(c, "") for c in range(width)] for row in grid]

    # Some sites omit a placeholder cell in header and ordinary rows,
    # but have an extra 'Total / Each' cell for certain categories.
    # Align currency columns on the right if the table has a mixture
    # of rows with and without that descriptor column.
    monetary = re.compile(r"^(?:[$£€]\s*)?-?\d[\d,]*(?:\.\d+)?%?$|^[$£€]\s*\d")
    if width >= 3 and any(len([x for x in row if x]) == width for row in rows):
        adjusted = []
        for row in rows:
            nonempty = [x for x in row if x]
            if (len(nonempty) == width - 1 and len(nonempty) >= 3
                    and monetary.match(nonempty[-1])
                    and monetary.match(nonempty[-2])
                    and not monetary.match(nonempty[0])):
                adjusted.append([nonempty[0]] + [""] * (width - len(nonempty)) + nonempty[1:])
            else:
                adjusted.append(row)
        rows = adjusted

    # Preserve source header text, and name only otherwise empty columns.
    first = trs[0]
    first_cells = [c for c in first.find_all(["th", "td"])
                   if c.find_parent("tr") is first]
    has_header = any(c.name == "th" for c in first_cells)
    # Some government pages use <td> instead of <th> for headings.
    if not has_header and rows:
        first_labels = [x.lower() for x in rows[0] if x]
        common_labels = {"category", "net", "gross", "rate", "amount",
                         "payment basis", "weekly rate", "maximum weekly rate",
                         "client category", "description", "age"}
        has_header = (len(first_labels) >= 2 and
                      sum(x in common_labels for x in first_labels) >= 2)
    if has_header:
        header, data = rows[0][:], rows[1:]
        # Align compact headers such as 'Category | Net | Gross' with
        # rows that add an intervening 'Total / Each' descriptor.
        nonempty_header = [v for v in header if v]
        if (len(nonempty_header) == width - 1 and width >= 4
                and header[-1] == "" and nonempty_header[0].lower() in
                {"category", "client category"}):
            header = [nonempty_header[0], "Payment basis"] + nonempty_header[1:]
        header = [value or f"Column {i+1}" for i, value in enumerate(header)]
    else:
        header = [f"Column {i+1}" for i in range(width)]
        data = rows

    caption = table.find("caption", recursive=False)
    caption_label = cell_text(caption) if caption else ""
    lines = [f"### Table: {caption_label}" if caption_label else "### Table"]
    lines.extend(["| " + " | ".join(header) + " |",
                  "| " + " | ".join(["---"] * width) + " |"])
    lines.extend("| " + " | ".join(row) + " |" for row in data)
    return lines + [""]


# ============================================================
# CLEAN HTML PAGE
# ============================================================

def clean_page(html, url):

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    # --------------------------------------------------------
    # Remove things we don't want
    # --------------------------------------------------------

    for tag in soup.find_all([
        "script",
        "style",
        "noscript",
        "nav",
        "header",
        "footer",
        "form",
        "svg",
    ]):

        tag.decompose()


    main = find_main_content(soup)


    # --------------------------------------------------------
    # Remove "Previous rates" section
    #
    # Everything after the heading is removed.
    # --------------------------------------------------------

    for element in main.find_all(
        ["h1", "h2", "h3", "h4", "h5", "h6"]
    ):

        if is_previous_rates_heading(element):

            # Remove this heading and everything after it
            current = element

            while current:

                next_element = current.find_next_sibling()

                current.decompose()

                current = next_element

            break


    # --------------------------------------------------------
    # Page title
    # --------------------------------------------------------

    title_tag = soup.find("title")

    title = (
        title_tag.get_text(
            " ",
            strip=True
        )
        if title_tag
        else ""
    )


    # --------------------------------------------------------
    # Extract content
    # --------------------------------------------------------

    output = []

    output.append("---")
    output.append(f"title: {title}")
    output.append(f"url: {url}")
    output.append("---")
    output.append("")


    # --------------------------------------------------------
    # Process elements in document order
    # --------------------------------------------------------

    for element in main.find_all(
        [
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "p",
            "ul",
            "ol",
            "table",
        ]
    ):

        # Text contained in a table has already been extracted.
        if element.name != "table" and element.find_parent("table"):
            continue

        # ----------------------------------------------------
        # HEADINGS
        # ----------------------------------------------------

        if element.name in [
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
        ]:

            text = element.get_text(
                " ",
                strip=True
            )

            if text:
                level = int(
                    element.name[1]
                )

                output.append(
                    f"{'#' * level} {text}"
                )
                output.append("")


        # ----------------------------------------------------
        # PARAGRAPHS
        # ----------------------------------------------------

        elif element.name == "p":

            text = element.get_text(
                " ",
                strip=True
            )

            if text:
                output.append(text)
                output.append("")


        # ----------------------------------------------------
        # LISTS
        #
        # Only process direct/leaf <li> elements.
        # This prevents parent <li>s from swallowing all
        # their nested children.
        # ----------------------------------------------------

        elif element.name in ["ul", "ol"]:

            # Avoid processing nested lists repeatedly.
            if element.find_parent(
                ["ul", "ol"]
            ):
                continue

            for li in element.find_all(
                "li",
                recursive=True
            ):

                # If this li contains child li elements,
                # don't output the parent's recursive text.
                if li.find("li"):
                    continue

                text = li.get_text(
                    " ",
                    strip=True
                )

                if not text:
                    continue

                # Navigation-only links are not useful as
                # policy content.
                #
                # If the li consists essentially of a link,
                # skip it.
                links = li.find_all("a")

                if links:

                    text_without_links = li.get_text(
                        " ",
                        strip=True
                    )

                    link_text = " ".join(
                        link.get_text(
                            " ",
                            strip=True
                        )
                        for link in links
                    ).strip()

                    if (
                        text_without_links == link_text
                        and link_text
                    ):
                        continue

                output.append(
                    f"- {text}"
                )

            output.append("")


        # ----------------------------------------------------
        # TABLES
        # ----------------------------------------------------

        elif element.name == "table":
            # Nested tables are not emitted a second time.
            if element.find_parent("table"):
                continue
            output.extend(table_to_markdown(element))


    # --------------------------------------------------------
    # Remove duplicate blank lines / duplicate content
    # --------------------------------------------------------

    cleaned = []

    previous = None

    for line in output:

        line = line.rstrip()

        cleaned.append(line)

        previous = line


    # Remove excessive blank lines
    final_lines = []

    blank_count = 0

    for line in cleaned:

        if not line.strip():

            blank_count += 1

            if blank_count <= 2:
                final_lines.append("")

        else:

            blank_count = 0
            final_lines.append(line)


    return "\n".join(final_lines).strip() + "\n"


# ============================================================
# DISCOVER LINKS
# ============================================================

def discover_urls(html, current_url):

    soup = BeautifulSoup(
        html,
        "html.parser"
    )

    main = find_main_content(soup)

    discovered = []


    # --------------------------------------------------------
    # Link text prefixes to exclude
    # --------------------------------------------------------

    EXCLUDED_LINK_PREFIXES = (
        "previous",
        "at ",
    )


    # --------------------------------------------------------
    # Walk through links in document order
    # --------------------------------------------------------

    for element in main.find_all(
        [
            "h1",
            "h2",
            "h3",
            "h4",
            "h5",
            "h6",
            "a",
        ]
    ):

        # ----------------------------------------------------
        # Stop completely at "Previous rates" heading
        # ----------------------------------------------------

        if is_previous_rates_heading(element):
            break


        # ----------------------------------------------------
        # Only process links
        # ----------------------------------------------------

        if element.name != "a":
            continue


        href = element.get("href")

        if not href:
            continue


        # ----------------------------------------------------
        # Check visible link text
        # ----------------------------------------------------

        link_text = element.get_text(
            " ",
            strip=True
        )


        # ----------------------------------------------------
        # Exclude links beginning with:
        #
        # Previous...
        # At ...
        # ----------------------------------------------------

        if link_text.lower().startswith(
            EXCLUDED_LINK_PREFIXES
        ):
            print(
                f"  SKIP LINK: {link_text}"
            )
            continue


        # ----------------------------------------------------
        # Build absolute URL
        # ----------------------------------------------------

        url = normalise_url(
            href,
            current_url
        )

        if not url:
            continue


        # ----------------------------------------------------
        # URL scope
        # ----------------------------------------------------

        if not is_map_url(url):
            continue


        # ----------------------------------------------------
        # URL exclusions
        # ----------------------------------------------------

        if should_exclude_url(url):
            continue


        discovered.append(url)


    return discovered

# ============================================================
# SAFE FILENAME
# ============================================================

def safe_filename(url):

    parsed = urlparse(url)

    path = parsed.path.strip("/")

    if not path:
        path = "index"

    filename = path.replace(
        "/",
        "__"
    )

    filename = re.sub(
        r"[^A-Za-z0-9._-]+",
        "_",
        filename
    )

    if not filename.lower().endswith(".md"):

        filename += ".md"

    return filename


# ============================================================
# SAVE PAGE
# ============================================================

def save_page(url, markdown):

    parsed = urlparse(url)

    # Convert URL path into a local folder structure
    path = parsed.path.strip("/")

    # If URL ends with /index.html, treat the containing
    # directory as the page folder.
    if path.endswith("/index.html"):
        relative_path = path[:-len("index.html")]
        filename = "index.md"
    else:
        relative_path = os.path.dirname(path)
        filename = os.path.basename(path)

        # Remove .html extension
        filename = re.sub(
            r"\.html?$",
            "",
            filename,
            flags=re.IGNORECASE
        )

        filename += ".md"

    # Build local directory
    output_dir = os.path.join(
        OUTPUT_DIR,
        relative_path
    )

    os.makedirs(
        output_dir,
        exist_ok=True
    )

    filepath = os.path.join(
        output_dir,
        filename
    )

    with open(
        filepath,
        "w",
        encoding="utf-8"
    ) as f:

        f.write(markdown)

    return filepath

# ============================================================
# MAIN CRAWLER
# ============================================================

def main():

    start_url = normalise_url(
        START_URL
    )

    queue = deque([
        start_url
    ])

    discovered = {
        start_url
    }

    visited = set()

    failures = []

    inventory = []


    while queue:

        if (
            MAX_PAGES is not None
            and len(visited) >= MAX_PAGES
        ):
            break


        url = queue.popleft()

        if url in visited:
            continue

        visited.add(url)

        print()
        print("=" * 80)
        print(
            f"PAGE {len(visited)}"
            + (
                f" / {MAX_PAGES}"
                if MAX_PAGES
                else ""
            )
        )
        print(url)


        # ----------------------------------------------------
        # Exclusion safety check
        # ----------------------------------------------------

        if should_exclude_url(url):

            print("SKIPPED: excluded URL")
            continue


        # ----------------------------------------------------
        # Download
        # ----------------------------------------------------

        html = get_page(url)

        if html is None:

            failures.append(url)

            continue


        # ----------------------------------------------------
        # Extract and save content
        # ----------------------------------------------------

        markdown = clean_page(
            html,
            url
        )

        filepath = save_page(
            url,
            markdown
        )

        print(
            f"SAVED: {filepath}"
        )


        # ----------------------------------------------------
        # Record inventory
        # ----------------------------------------------------

        inventory.append({
            "url": url,
            "file": filepath,
        })


        # ----------------------------------------------------
        # Discover links
        #
        # discover_urls() automatically stops at
        # "Previous rates".
        # ----------------------------------------------------

        new_urls = discover_urls(
            html,
            url
        )


        added = 0

        for new_url in new_urls:

            if new_url in discovered:
                continue

            if new_url in visited:
                continue

            discovered.add(new_url)

            queue.append(new_url)

            added += 1


        print(
            f"NEW LINKS: {added}"
        )

        print(
            f"QUEUE: {len(queue)}"
        )

        print(
            f"DISCOVERED: {len(discovered)}"
        )


        time.sleep(
            REQUEST_DELAY
        )


    # ========================================================
    # WRITE INVENTORY
    # ========================================================

    inventory_path = os.path.join(
        OUTPUT_DIR,
        "_url_inventory.txt"
    )

    with open(
        inventory_path,
        "w",
        encoding="utf-8"
    ) as f:

        for item in inventory:

            f.write(
                f"{item['url']}\t"
                f"{item['file']}\n"
            )


    # ========================================================
    # WRITE FAILURES
    # ========================================================

    failures_path = os.path.join(
        OUTPUT_DIR,
        "_failed_urls.txt"
    )

    with open(
        failures_path,
        "w",
        encoding="utf-8"
    ) as f:

        for url in failures:
            f.write(
                url + "\n"
            )


    # ========================================================
    # SUMMARY
    # ========================================================

    print()
    print("=" * 80)
    print("CRAWL COMPLETE")
    print("=" * 80)

    print(
        f"Pages visited:    {len(visited)}"
    )

    print(
        f"Pages saved:      {len(inventory)}"
    )

    print(
        f"URLs discovered:  {len(discovered)}"
    )

    print(
        f"Failures:         {len(failures)}"
    )

    print(
        f"Output directory: {OUTPUT_DIR}"
    )

    print(
        f"Inventory:        {inventory_path}"
    )

    print(
        f"Failures file:    {failures_path}"
    )


# ============================================================
# RUN
# ============================================================

if __name__ == "__main__":
    main()
