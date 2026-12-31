#!/usr/bin/env python3

# Copyright © Teal Dulcet

# Run: python3 topicbox.py

import atexit
import base64
import csv
import io
import locale
import logging
import os
import platform
import re
import sys
import textwrap
import zipfile
from collections import Counter
from datetime import datetime, timedelta, timezone
from itertools import starmap
from json.decoder import JSONDecodeError

import matplotlib.pyplot as plt
import requests
import urllib3
from requests.exceptions import HTTPError, RequestException

locale.setlocale(locale.LC_ALL, "")

session = requests.Session()
session.headers["User-Agent"] = (
	f"Thunderbird Metrics ({session.headers['User-Agent']} {platform.python_implementation()}/{platform.python_version()})"
)
session.mount("https://", requests.adapters.HTTPAdapter(max_retries=urllib3.util.Retry(3, backoff_factor=1, allowed_methods=None)))
atexit.register(session.close)

TOPICBOX_BASE_URL = "https://thunderbird.topicbox.com/"
TOPICBOX_API_URL = f"{TOPICBOX_BASE_URL}jmap"
ACCOUNT_ID = "d9235ee6-1811-11e8-a2b4-c45ae5388869"

# 1 = Weekly, 2 = Monthly, 3 = Quarterly, 4 = Yearly
PERIOD = 3

PERIODS = {1: "Week", 2: "Month", 3: "Quarter", 4: "Year"}


def get_period(date):
	if PERIOD == 1:
		cal = date.isocalendar()
		return cal.year, cal.week
	if PERIOD == 2:
		return date.year, date.month
	if PERIOD == 3:
		return date.year, (date.month - 1) // 3
	if PERIOD == 4:
		return date.year
	return None


def output_period(date):
	if PERIOD == 1:
		return f"Week {date:%V, %G}"
	if PERIOD == 2:
		return f"{date:%B %Y}"
	if PERIOD == 3:
		return f"Quarter {(date.month - 1) // 3 + 1}, {date:%Y}"
	if PERIOD == 4:
		return f"{date:%Y}"
	return None


# r"([]!#()*+.<>[\\_`{|}-])"
MARKDOWN_ESCAPE = re.compile(r"([]!#*<>[\\_`|])")


def output_markdown_table(rows, header, hide=False):
	rows.insert(0, header)
	rows = [[MARKDOWN_ESCAPE.sub(r"\\\1", col) for col in row] for row in rows]
	lens = [max(*map(len, col), 2) for col in zip(*rows)]
	rows.insert(1, ["-" * alen for alen in lens])
	aformat = " | ".join(f"{{:<{alen}}}" for alen in lens)

	if hide:
		print("<details>\n<summary>Click to show the table</summary>\n")

	print("\n".join(starmap(aformat.format, rows)))

	if hide:
		print("\n</details>")


def fig_to_data_uri(fig):
	with io.BytesIO() as buf:
		fig.savefig(buf, format="svg", bbox_inches="tight")
		plt.close(fig)

		# "data:image/svg+xml," + quote(buf.getvalue())
		return "data:image/svg+xml;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


def output_stacked_bar_graph(adir, labels, stacks, title, xlabel, ylabel, legend):
	fig, ax = plt.subplots(figsize=(12, 8))

	ax.margins(0.01)

	# Set the width for each bar in the bar graph to 90% of the time difference between them
	days = 6 if PERIOD == 1 else 26 if PERIOD == 2 else 81 if PERIOD == 3 else 328 if PERIOD == 4 else 0
	widths = [timedelta(days)] + [(labels[i] - labels[i + 1]) * 0.9 for i in range(len(labels) - 1)]
	cum = [0] * len(labels)

	for name, values in stacks.items():
		ax.bar(labels, values, width=widths, bottom=cum, label=name)
		for i in range(len(cum)):
			cum[i] += values[i]

	ax.ticklabel_format(axis="y", useLocale=True)
	ax.set_xlabel(xlabel)
	ax.set_ylabel(ylabel)
	ax.set_title(title)
	ax.legend(title=legend)

	fig.savefig(os.path.join(adir, f"{title.replace('/', '-')}.png"), dpi=300, bbox_inches="tight")

	print(f"\n![{title}]({fig_to_data_uri(fig)})\n")


def fromisoformat(date_string):
	return datetime.fromisoformat(date_string[:-1] + "+00:00" if date_string.endswith("Z") else date_string)


def output_isoformat(date):
	output = date.isoformat()
	return output[:-6] + "Z" if output.endswith("+00:00") else output


def jmap(method_calls):
	try:
		r = session.post(
			TOPICBOX_API_URL,
			json={"using": ["urn:ietf:params:jmap:core", "urn:ietf:params:jmap:mail"], "methodCalls": method_calls},
			timeout=30,
		)
		r.raise_for_status()
		data = r.json()
	except HTTPError as e:
		logging.critical("%s\n%r", e, r.text, exc_info=True)
		sys.exit(1)
	except (RequestException, JSONDecodeError) as e:
		logging.critical("%s: %s", type(e).__name__, e, exc_info=True)
		sys.exit(1)

	return data["methodResponses"]


def main():
	if len(sys.argv) != 1:
		print(f"Usage: {sys.argv[0]}", file=sys.stderr)
		sys.exit(1)

	logging.basicConfig(level=logging.INFO, format="%(filename)s: [%(asctime)s]  %(levelname)s: %(message)s")

	now = datetime.now(timezone.utc)
	if PERIOD == 1:
		year = now.year
		month = now.month
		day = now.day - now.weekday() - 7
		if day < 1:
			month -= 1
			if month < 1:
				year -= 1
				# month += 12
	elif PERIOD == 2:
		year = now.year
		month = now.month - 1
		if month < 1:
			year -= 1
			# month += 12
	elif PERIOD == 3:
		year = now.year
		month = now.month - 3
		if month < 1:
			year -= 1
			# month += 12
	elif PERIOD == 4:
		year = now.year - 1

	start_date = max(
		datetime(year - (10 if PERIOD <= 2 else 20), 1, 1, tzinfo=timezone.utc), datetime(2018, 8, 1, tzinfo=timezone.utc)
	)
	if PERIOD == 1:
		weekday = start_date.weekday()
		if weekday:
			start_date -= timedelta(6 - weekday)
	elif PERIOD == 3:
		month = (start_date.month - 1) % 3
		if month:
			start_date = start_date.replace(month=start_date.month - month)
	elif PERIOD == 4:
		if start_date.month - 1:
			start_date = start_date.replace(month=1)

	dates = []
	date = start_date
	while date < now:
		if PERIOD == 1:
			adate = date + timedelta(weeks=1)
		elif PERIOD == 2:
			year = date.year
			month = date.month + 1
			if month > 12:
				year += 1
				month -= 12
			adate = date.replace(year=year, month=month)
		elif PERIOD == 3:
			year = date.year
			month = date.month + 3
			if month > 12:
				year += 1
				month -= 12
			adate = date.replace(year=year, month=month)
		elif PERIOD == 4:
			year = date.year + 1
			adate = date.replace(year=year)

		dates.append((date, adate))
		date = adate

	dates.pop()
	# end_date, _ = dates[-1]

	adir = os.path.join(f"{now:w%V-%G}", "support")

	os.makedirs(adir, exist_ok=True)

	print("## 📧 Topicbox Mailing Lists (thunderbird.topicbox.com)\n")

	print(f"Data as of: {now:%Y-%m-%d %H:%M:%S%z}\n")

	data = jmap([["Group/get", {"accountId": ACCOUNT_ID, "ids": None}, "grp"]])

	adata = data[0][1]["list"]
	mailbox_ids = [g["archiveMailboxId"] for g in adata]
	mailboxs = {g["archiveMailboxId"]: g for g in adata}

	print("### Mailing Lists Overview\n")
	output_markdown_table(
		[
			(
				f"{fromisoformat(g['created']):%Y-%m-%d}",
				g["name"],
				textwrap.shorten(g["description"], 80, placeholder="…"),
				f"{TOPICBOX_BASE_URL}groups/{g['identifier']}",
			)
			for g in mailboxs.values()
		],
		("Created", "Name", "Description", "URL"),
	)

	method_calls = []
	for i, mb_id in enumerate(mailbox_ids):
		date = fromisoformat(mailboxs[mb_id]["created"])
		for j, (start, end) in enumerate(dates):
			if end > date:
				method_calls.append([
					"Email/query",
					{
						"accountId": ACCOUNT_ID,
						"filter": {"inMailbox": mb_id, "after": output_isoformat(start), "before": output_isoformat(end)},
						"collapseThreads": True,
						"limit": 0,
						"calculateTotal": True,
					},
					f"g{i:02d}m{j:02d}",
				])

	threads = {get_period(date): Counter() for date, _ in dates}

	data = jmap(method_calls)

	for _name, result, call_id in data:
		if result["total"]:
			mb_id = mailbox_ids[int(call_id[1:3])]
			date, _ = dates[int(call_id[4:6])]
			threads[get_period(date)][mb_id] = result["total"]

	labels = [date for date, _ in reversed(dates)]
	created_mailbox = {g["name"]: [] for g in mailboxs.values()}

	with zipfile.ZipFile(os.path.join(adir, "attachments.zip"), "a", compression=zipfile.ZIP_DEFLATED) as myzip, io.StringIO(
		newline=""
	) as csvfile:
		writer = csv.DictWriter(csvfile, ("Date", "Total Threads", *(g["name"] for g in mailboxs.values())))

		writer.writeheader()

		rows = []
		for date, _ in reversed(dates):
			thread_counts = threads[get_period(date)]
			count = sum(thread_counts.values())

			writer.writerow({
				"Date": output_period(date),
				"Total Threads": count,
				**{mailboxs[key]["name"]: value for key, value in thread_counts.items()},
			})

			rows.append((
				output_period(date),
				f"{count:n}",
				", ".join(f"{mailboxs[key]['name']}: {value:n}" for key, value in thread_counts.most_common(5)),
			))

			for g in mailboxs.values():
				created_mailbox[g["name"]].append(thread_counts[g["archiveMailboxId"]])

		myzip.writestr("Topicbox.csv", csvfile.getvalue())

	print(f"\n### Total Email Threads by {PERIODS[PERIOD]}\n")
	output_stacked_bar_graph(
		adir, labels, created_mailbox, f"Topicbox Email Threads by {PERIODS[PERIOD]}", "Date", "Total Created", "Mailing List"
	)
	output_markdown_table(rows, (PERIODS[PERIOD], "Threads", "Mailing Lists (top 5)"), True)


if __name__ == "__main__":
	main()
