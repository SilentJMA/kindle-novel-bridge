#!/usr/bin/env python3
"""kindle-novel-bridge

Self-hosted bridge between lightnovel-crawler (300+ novel sources) and
KOReader's OPDS catalog browser on a jailbroken Kindle.

Exposes:
  /            tiny web UI (search, add, watch progress)
  /opds        OPDS 1.2 catalog root (add this in KOReader)
  /opds/search OpenSearch: search all lncrawl sources from the Kindle
  /epub/<name> download EPUBs
  /api/*       JSON API used by the web UI
"""

import html
import io
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.request
import uuid
import zipfile
from pathlib import Path
from threading import RLock, Thread
from urllib.parse import quote, unquote, urlparse
from xml.sax.saxutils import escape

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

DATA = Path(os.environ.get("NBR_DATA", "/data"))
LIBRARY = DATA / "library"
WORK = DATA / "work"
LOGS = DATA / "logs"
for d in (LIBRARY, WORK, LOGS):
    d.mkdir(parents=True, exist_ok=True)

JOBS_FILE = DATA / "jobs.json"
JOBS_LOCK = RLock()
MAX_RESUME_ATTEMPTS = int(os.environ.get("NBR_MAX_RESUME_ATTEMPTS", "3"))
SOURCE_COOLDOWN = float(os.environ.get("NBR_SOURCE_COOLDOWN", "3600"))

app = FastAPI()

# Generated from `lncrawl sources list -o json` by scripts/generate_providers.py
# (run it with --check to verify); searchable=True means lncrawl can search that
# source by title, the others are crawl-by-URL.
SOURCES = [
    {'id': 'relibrary', 'name': 'Relibrary', 'url': 'https://re-library.com/', 'searchable': False, 'language': 'en'},
    {'id': 'rpgnovels-2', 'name': 'Rpgnovels (rpgnovels.com)', 'url': 'https://rpgnovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'rpgnovels', 'name': 'Rpgnovels (rpgnoob.wordpress.com)', 'url': 'https://rpgnoob.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'r18novel', 'name': 'R18Novel', 'url': 'https://r18novel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'readmtl', 'name': 'Readmtl', 'url': 'https://readmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'requiemtls', 'name': 'Requiemtls', 'url': 'https://requiemtls.com/', 'searchable': False, 'language': 'en'},
    {'id': 'royalroad', 'name': 'Royalroad', 'url': 'https://www.royalroad.com/', 'searchable': False, 'language': 'en'},
    {'id': 'readonlinenovels', 'name': 'Readonlinenovels', 'url': 'http://readonlinenovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'readnovelfull', 'name': 'Readnovelfull', 'url': 'https://readnovelfull.com/', 'searchable': False, 'language': 'en'},
    {'id': 'ranobes-2', 'name': 'Ranobes (ranobes.top)', 'url': 'https://ranobes.top/', 'searchable': False, 'language': 'en'},
    {'id': 'ranobes', 'name': 'Ranobes (ranobes.net)', 'url': 'https://ranobes.net/', 'searchable': False, 'language': 'en'},
    {'id': 'readlightnovelorg', 'name': 'Readlightnovelorg (www.readlightnovel.me)', 'url': 'https://www.readlightnovel.me/', 'searchable': False, 'language': 'en'},
    {'id': 'readlightnovelorg-2', 'name': 'Readlightnovelorg (www.readlightnovel.today)', 'url': 'https://www.readlightnovel.today/', 'searchable': False, 'language': 'en'},
    {'id': 'readwn', 'name': 'Readwn', 'url': 'https://www.readwn.com/', 'searchable': False, 'language': 'en'},
    {'id': 'readwebnovels', 'name': 'Readwebnovels', 'url': 'https://readwebnovels.net/', 'searchable': True, 'language': 'en'},
    {'id': 'rubymaybetranslations', 'name': 'Rubymaybetranslations', 'url': 'https://rubymaybetranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'revengernovel', 'name': 'Revengernovel', 'url': 'https://revengernovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'reaperscans', 'name': 'Reaperscans', 'url': 'https://reaperscans.com/', 'searchable': False, 'language': 'en'},
    {'id': 'readlightnovelcc-2', 'name': 'Readlightnovelcc (www.readlightnovel.cc)', 'url': 'https://www.readlightnovel.cc/', 'searchable': False, 'language': 'en'},
    {'id': 'readlightnovelcc', 'name': 'Readlightnovelcc (m.readlightnovel.cc)', 'url': 'https://m.readlightnovel.cc/', 'searchable': False, 'language': 'en'},
    {'id': 'inadequatetrans', 'name': 'Inadequatetrans', 'url': 'https://inadequatetranslations.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'isotls', 'name': 'Isotls', 'url': 'https://www.isotls.com/', 'searchable': False, 'language': 'en'},
    {'id': 'infinitetrans', 'name': 'Infinitetrans', 'url': 'https://infinitenoveltranslations.net/', 'searchable': False, 'language': 'en'},
    {'id': 'snowycodex', 'name': 'Snowycodex', 'url': 'https://snowycodex.com/', 'searchable': False, 'language': 'en'},
    {'id': 'inkitt', 'name': 'Inkitt', 'url': 'https://www.inkitt.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelight', 'name': 'Novelight', 'url': 'https://novelight.net/', 'searchable': False, 'language': 'en'},
    {'id': 'novelrare', 'name': 'Novelrare', 'url': 'https://novelrare.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelhall', 'name': 'Novelhall', 'url': 'https://www.novelhall.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelfire', 'name': 'Novelfire', 'url': 'https://novelfire.net/', 'searchable': True, 'language': 'en'},
    {'id': 'noicetranslations', 'name': 'Noicetranslations', 'url': 'https://noicetranslations.blogspot.com/', 'searchable': True, 'language': 'en'},
    {'id': 'novel-bin.net', 'name': 'Novel Bin.Net', 'url': 'https://novel-bin.net/', 'searchable': False, 'language': 'en'},
    {'id': 'novelpub', 'name': 'Novelpub', 'url': 'https://www.novelpub.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novellatte', 'name': 'Novellatte', 'url': 'https://novellatte.blogspot.com/', 'searchable': True, 'language': 'en'},
    {'id': 'novelbuddy-3', 'name': 'Novelbuddy (novelbuddy.me)', 'url': 'https://novelbuddy.me/', 'searchable': True, 'language': 'en'},
    {'id': 'novelbuddy-2', 'name': 'Novelbuddy (novelbuddy.io)', 'url': 'https://novelbuddy.io/', 'searchable': True, 'language': 'en'},
    {'id': 'novelbuddy', 'name': 'Novelbuddy (novelbuddy.com)', 'url': 'https://novelbuddy.com/', 'searchable': True, 'language': 'en'},
    {'id': 'novelpassion', 'name': 'Novelpassion', 'url': 'https://www.novelpassion.com/', 'searchable': False, 'language': 'en'},
    {'id': 'nobadnovel', 'name': 'Nobadnovel', 'url': 'https://www.nobadnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelcool', 'name': 'Novelcool', 'url': 'https://www.novelcool.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelmao', 'name': 'Novelmao', 'url': 'https://novelmao.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novel-bin', 'name': 'Novel Bin', 'url': 'https://novel-bin.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelhard', 'name': 'Novelhard', 'url': 'https://novelhard.com/', 'searchable': True, 'language': 'en'},
    {'id': 'novelww', 'name': 'Novelww', 'url': 'https://novelww.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelhi', 'name': 'Novelhi', 'url': 'https://novelhi.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelfullin', 'name': 'Novelfullin', 'url': 'https://www.novelfull.in/', 'searchable': False, 'language': 'en'},
    {'id': 'novelphoenix', 'name': 'Novelphoenix', 'url': 'https://novelphoenix.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelmtl', 'name': 'Novelmtl', 'url': 'https://www.novelmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelnextz', 'name': 'Novelnextz', 'url': 'https://novelnextz.com/', 'searchable': False, 'language': 'en'},
    {'id': 'nyxtranslation', 'name': 'Nyxtranslation (nyx-translation.com)', 'url': 'https://nyx-translation.com/', 'searchable': False, 'language': 'en'},
    {'id': 'nyxtranslation-2', 'name': 'Nyxtranslation (nyxtranslation.home.blog)', 'url': 'https://nyxtranslation.home.blog/', 'searchable': False, 'language': 'en'},
    {'id': 'novlove', 'name': 'Novlove', 'url': 'https://novlove.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelbin.net', 'name': 'Novelbin.Net', 'url': 'https://novelbin.net/', 'searchable': False, 'language': 'en'},
    {'id': 'novelupdatescc', 'name': 'Novelupdatescc', 'url': 'https://www.novelupdates.cc/', 'searchable': False, 'language': 'en'},
    {'id': 'novellive-2', 'name': 'Novellive (novellive.app)', 'url': 'https://novellive.app/', 'searchable': False, 'language': 'en'},
    {'id': 'novellive-3', 'name': 'Novellive (novellive.org)', 'url': 'https://novellive.org/', 'searchable': False, 'language': 'en'},
    {'id': 'novellive-4', 'name': 'Novellive (noveltrust.com)', 'url': 'https://noveltrust.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novellive', 'name': 'Novellive (lightnovelpub.me)', 'url': 'https://lightnovelpub.me/', 'searchable': False, 'language': 'en'},
    {'id': 'novelfulll', 'name': 'Novelfulll', 'url': 'https://novelfulll.com/', 'searchable': False, 'language': 'en'},
    {'id': 'noblemtl', 'name': 'Noblemtl', 'url': 'https://noblemtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelgate', 'name': 'Novelgate', 'url': 'https://home.novel-gate.com/', 'searchable': True, 'language': 'en'},
    {'id': 'novel27', 'name': 'Novel27', 'url': 'https://novel27.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelspl', 'name': 'Novelspl', 'url': 'https://www.novels.pl/', 'searchable': False, 'language': 'en'},
    {'id': 'novelfullme', 'name': 'Novelfullme', 'url': 'https://novelfull.me/', 'searchable': False, 'language': 'en'},
    {'id': 'novelsonline', 'name': 'Novelsonline', 'url': 'https://novelsonline.net/', 'searchable': False, 'language': 'en'},
    {'id': 'novelonlinefree', 'name': 'Novelonlinefree', 'url': 'https://novelonlinefree.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelfull', 'name': 'Novelfull (novelfull.com)', 'url': 'http://novelfull.com/', 'searchable': False, 'language': 'en'},
    {'id': 'novelfull-2', 'name': 'Novelfull (novelfull.net)', 'url': 'https://novelfull.net/', 'searchable': False, 'language': 'en'},
    {'id': 'novelarrow', 'name': 'Novelarrow', 'url': 'https://novelarrow.com/', 'searchable': False, 'language': 'en'},
    {'id': 'gooseberrytl', 'name': 'Gooseberrytl', 'url': 'https://gooseberrytl.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'gravitytales', 'name': 'Gravitytales', 'url': 'https://gravitytales.com/', 'searchable': True, 'language': 'en'},
    {'id': 'genesistls', 'name': 'Genesistls', 'url': 'https://genesistls.com/', 'searchable': False, 'language': 'en'},
    {'id': 'zenithnovels', 'name': 'Zenithnovels', 'url': 'http://zenithnovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'zetrotranslation', 'name': 'Zetrotranslation', 'url': 'https://zetrotranslation.com/', 'searchable': True, 'language': 'en'},
    {'id': '88tang', 'name': '88Tang', 'url': 'https://88tangeatdrinkread.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'teanovel', 'name': 'Teanovel', 'url': 'https://www.teanovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'translatinotaku', 'name': 'Translatinotaku', 'url': 'https://translatinotaku.net/', 'searchable': False, 'language': 'en'},
    {'id': 'toonily', 'name': 'Toonily', 'url': 'https://toonily.com/', 'searchable': False, 'language': 'en'},
    {'id': 'tapread', 'name': 'Tapread', 'url': 'https://www.tapread.com/', 'searchable': False, 'language': 'en'},
    {'id': 'tomotrans', 'name': 'Tomotrans', 'url': 'https://tomotranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'tigertranslations', 'name': 'Tigertranslations', 'url': 'https://tigertranslations.org/', 'searchable': False, 'language': 'en'},
    {'id': 'sonicmtl', 'name': 'Sonicmtl', 'url': 'https://www.sonicmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'shanghaifantasy', 'name': 'Shanghaifantasy', 'url': 'https://shanghaifantasy.com/', 'searchable': False, 'language': 'en'},
    {'id': 'sleepytrans', 'name': 'Sleepytrans', 'url': 'https://sleepytranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'shalvation', 'name': 'Shalvation', 'url': 'https://shalvationtranslations.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'skydemonorder', 'name': 'Skydemonorder', 'url': 'https://skydemonorder.com/', 'searchable': False, 'language': 'en'},
    {'id': 'silvernekoscanlations', 'name': 'Silvernekoscanlations', 'url': 'https://silvernekoscanlations.home.blog/', 'searchable': False, 'language': 'en'},
    {'id': 'scribblehub', 'name': 'Scribblehub', 'url': 'https://www.scribblehub.com/', 'searchable': False, 'language': 'en'},
    {'id': 'stabbingwithasyringe', 'name': 'Stabbingwithasyringe', 'url': 'https://stabbingwithasyringe.home.blog/', 'searchable': False, 'language': 'en'},
    {'id': 'sammyandpassion', 'name': 'Sammyandpassion', 'url': 'https://sammyandpassion.com/', 'searchable': True, 'language': 'en'},
    {'id': 'smnovels', 'name': 'Smnovels', 'url': 'https://smnovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'secondlifetranslations', 'name': 'Secondlifetranslations', 'url': 'https://secondlifetranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'americanfaux', 'name': 'Americanfaux', 'url': 'https://americanfaux.com/', 'searchable': False, 'language': 'en'},
    {'id': 'asianhobbyist', 'name': 'Asianhobbyist', 'url': 'https://www.asianhobbyist.com/', 'searchable': False, 'language': 'en'},
    {'id': 'ancientheartloss', 'name': 'Ancientheartloss', 'url': 'https://ancientheartloss.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'arcanetranslations', 'name': 'Arcanetranslations', 'url': 'https://arcanetranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'allnovel', 'name': 'Allnovel', 'url': 'https://www.allnovel.org/', 'searchable': False, 'language': 'en'},
    {'id': 'asurascans', 'name': 'Asurascans', 'url': 'https://asurascans.com/', 'searchable': False, 'language': 'en'},
    {'id': 'aquamanga', 'name': 'Aquamanga (aquareader.net)', 'url': 'https://aquareader.net/', 'searchable': False, 'language': 'en'},
    {'id': 'aquamanga-2', 'name': 'Aquamanga (aquareader.org)', 'url': 'https://aquareader.org/', 'searchable': False, 'language': 'en'},
    {'id': 'allnovelfull', 'name': 'Allnovelfull (allnovelfull.com)', 'url': 'https://allnovelfull.com/', 'searchable': False, 'language': 'en'},
    {'id': 'allnovelfull-2', 'name': 'Allnovelfull (allnovelfull.net)', 'url': 'https://allnovelfull.net/', 'searchable': False, 'language': 'en'},
    {'id': 'allnovelfull-3', 'name': 'Allnovelfull (novgo.net)', 'url': 'https://novgo.net/', 'searchable': False, 'language': 'en'},
    {'id': 'automtl', 'name': 'Automtl', 'url': 'https://automtl.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'asianovel_net', 'name': 'Asianovel Net (www.asianovel.net)', 'url': 'https://www.asianovel.net/', 'searchable': False, 'language': 'en'},
    {'id': 'asianovel_net-2', 'name': 'Asianovel Net (www.wuxiasky.net)', 'url': 'https://www.wuxiasky.net/', 'searchable': False, 'language': 'en'},
    {'id': 'fanfiction', 'name': 'Fanfiction', 'url': 'https://www.fanfiction.net/', 'searchable': False, 'language': 'en'},
    {'id': 'fringecapybara', 'name': 'Fringecapybara', 'url': 'https://www.fringecapybara.com/', 'searchable': False, 'language': 'en'},
    {'id': 'flyinglines', 'name': 'Flyinglines', 'url': 'https://www.flying-lines.com/', 'searchable': False, 'language': 'en'},
    {'id': 'freelightnovel', 'name': 'Freelightnovel', 'url': 'https://www.freelightnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'freemanga', 'name': 'Freemanga', 'url': 'https://freemanga.me/', 'searchable': False, 'language': 'en'},
    {'id': 'fanmtl', 'name': 'Fanmtl', 'url': 'https://www.fanmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'fansmtl', 'name': 'Fansmtl', 'url': 'https://www.fansmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'faqwiki', 'name': 'Faqwiki', 'url': 'https://faqwiki.xyz/', 'searchable': False, 'language': 'en'},
    {'id': 'freewebnovel', 'name': 'Freewebnovel', 'url': 'https://freewebnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'fictionpress', 'name': 'Fictionpress', 'url': 'https://www.fictionpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'fantasyworldonline', 'name': 'Fantasyworldonline', 'url': 'https://f-w-o.com/', 'searchable': True, 'language': 'en'},
    {'id': 'foxteller', 'name': 'Foxteller', 'url': 'https://www.foxteller.com/', 'searchable': False, 'language': 'en'},
    {'id': 'fuyuneko', 'name': 'Fuyuneko', 'url': 'https://www.fuyuneko.org/', 'searchable': False, 'language': 'en'},
    {'id': 'fenrirealm', 'name': 'Fenrirealm', 'url': 'https://fenrirealm.com/', 'searchable': False, 'language': 'en'},
    {'id': 'ontimestory', 'name': 'Ontimestory', 'url': 'https://ontimestory.eu/', 'searchable': True, 'language': 'en'},
    {'id': 'oppatranslations', 'name': 'Oppatranslations', 'url': 'https://www.oppatranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'oniichanyamete', 'name': 'Oniichanyamete', 'url': 'https://oniichanyamete.moe/', 'searchable': False, 'language': 'en'},
    {'id': 'otakutl', 'name': 'Otakutl', 'url': 'https://otakutl.blogspot.com/', 'searchable': True, 'language': 'en'},
    {'id': 'hyacinthbloom', 'name': 'Hyacinthbloom', 'url': 'https://hyacinthbloom.com/', 'searchable': True, 'language': 'en'},
    {'id': 'hiraethtranslation', 'name': 'Hiraethtranslation', 'url': 'https://hiraethtranslation.com/', 'searchable': False, 'language': 'en'},
    {'id': 'hui3r', 'name': 'Hui3R', 'url': 'https://hui3r.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'hostednovel', 'name': 'Hostednovel', 'url': 'https://hostednovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'mangaread', 'name': 'Mangaread', 'url': 'https://www.mangaread.org/', 'searchable': False, 'language': 'en'},
    {'id': 'mysticalmerries', 'name': 'Mysticalmerries', 'url': 'https://mysticalmerries.com/', 'searchable': False, 'language': 'en'},
    {'id': 'mvlempyr-2', 'name': 'Mvlempyr (www.mvlempyr.io)', 'url': 'https://www.mvlempyr.io/', 'searchable': False, 'language': 'en'},
    {'id': 'mvlempyr', 'name': 'Mvlempyr (www.mvlempyr.com)', 'url': 'https://www.mvlempyr.com/', 'searchable': False, 'language': 'en'},
    {'id': 'manhuaplus', 'name': 'Manhuaplus', 'url': 'https://manhuaplus.online/', 'searchable': False, 'language': 'en'},
    {'id': 'mydramanovel', 'name': 'Mydramanovel', 'url': 'https://mydramanovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'miraslation', 'name': 'Miraslation', 'url': 'https://www.miraslation.net/', 'searchable': False, 'language': 'en'},
    {'id': 'mangabuddy', 'name': 'Mangabuddy', 'url': 'https://mangabuddy.com/', 'searchable': False, 'language': 'en'},
    {'id': 'mangarosie-2', 'name': 'Mangarosie (mangarosie.me)', 'url': 'https://mangarosie.me/', 'searchable': False, 'language': 'en'},
    {'id': 'mangarosie', 'name': 'Mangarosie (mangarosie.love)', 'url': 'https://mangarosie.love/', 'searchable': False, 'language': 'en'},
    {'id': 'meganovel', 'name': 'Meganovel', 'url': 'https://www.meganovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'mangatoon', 'name': 'Mangatoon', 'url': 'https://mangatoon.mobi/', 'searchable': False, 'language': 'en'},
    {'id': 'maplesantl-2', 'name': 'Maplesantl (maplesantl.com)', 'url': 'https://maplesantl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'maplesantl', 'name': 'Maplesantl (maplesan9.wordpress.com)', 'url': 'https://maplesan9.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'machineslicedbread', 'name': 'Machineslicedbread', 'url': 'https://www.machineslicedbread.xyz/', 'searchable': False, 'language': 'en'},
    {'id': 'mangatx', 'name': 'Mangatx', 'url': 'https://mangatx.com/', 'searchable': False, 'language': 'en'},
    {'id': 'jobnib', 'name': 'Jobnib', 'url': 'https://jobnib.com/', 'searchable': False, 'language': 'en'},
    {'id': 'jpmtl', 'name': 'Jpmtl', 'url': 'https://jpmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'justatrans', 'name': 'Justatrans', 'url': 'https://justatranslatortranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'jrnovels', 'name': 'Jrnovels', 'url': 'https://jrnovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'crescentmoon', 'name': 'Crescentmoon', 'url': 'https://crescentmoon.blog/', 'searchable': False, 'language': 'en'},
    {'id': 'fu_kemao', 'name': 'Fu Kemao', 'url': 'https://comrademao.com/', 'searchable': False, 'language': 'en'},
    {'id': 'chrysanthemumgarden', 'name': 'Chrysanthemumgarden', 'url': 'https://chrysanthemumgarden.com/', 'searchable': False, 'language': 'en'},
    {'id': 'cangji', 'name': 'Cangji', 'url': 'https://cangji.net/', 'searchable': True, 'language': 'en'},
    {'id': 'creativenovels', 'name': 'Creativenovels', 'url': 'https://creativenovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'ckandawrites.online', 'name': 'Ckandawrites.Online', 'url': 'https://ckandawrites.online/', 'searchable': True, 'language': 'en'},
    {'id': 'chickengege', 'name': 'Chickengege', 'url': 'https://www.chickengege.org/', 'searchable': False, 'language': 'en'},
    {'id': 'chereads', 'name': 'Chereads', 'url': 'https://www.chereads.com/', 'searchable': False, 'language': 'en'},
    {'id': 'coffeemanga', 'name': 'Coffeemanga', 'url': 'https://coffeemanga.io/', 'searchable': False, 'language': 'en'},
    {'id': 'dobytranslations', 'name': 'Dobytranslations', 'url': 'https://dobytranslations.com/', 'searchable': True, 'language': 'en'},
    {'id': 'dobelyuwai', 'name': 'Dobelyuwai', 'url': 'https://dobelyuwai.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'dreamytranslations', 'name': 'Dreamytranslations', 'url': 'https://dreamy-translations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'demontrans', 'name': 'Demontrans', 'url': 'https://demontranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'duskblossoms', 'name': 'Duskblossoms', 'url': 'https://duskblossoms.com/', 'searchable': False, 'language': 'en'},
    {'id': 'daotranslate', 'name': 'Daotranslate (daotranslate.com)', 'url': 'https://daotranslate.com/', 'searchable': False, 'language': 'en'},
    {'id': 'daotranslate-2', 'name': 'Daotranslate (daotranslate.us)', 'url': 'https://daotranslate.us/', 'searchable': False, 'language': 'en'},
    {'id': 'dummynovels', 'name': 'Dummynovels', 'url': 'https://dummynovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'dragon_tea', 'name': 'Dragon Tea', 'url': 'https://dragontea.ink/', 'searchable': False, 'language': 'en'},
    {'id': 'dmtrans', 'name': 'Dmtrans', 'url': 'https://dmtranslationscn.com/', 'searchable': False, 'language': 'en'},
    {'id': 'divinedaolibrary', 'name': 'Divinedaolibrary', 'url': 'https://www.divinedaolibrary.com/', 'searchable': False, 'language': 'en'},
    {'id': 'volarenovels', 'name': 'Volarenovels', 'url': 'https://www.volarenovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'vipnovel', 'name': 'Vipnovel', 'url': 'https://vipnovel.com/', 'searchable': True, 'language': 'en'},
    {'id': 'vistrans', 'name': 'Vistrans', 'url': 'https://vistranslations.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'virlyce', 'name': 'Virlyce', 'url': 'https://www.virlyce.com/', 'searchable': False, 'language': 'en'},
    {'id': 'qidianunderground', 'name': 'Qidianunderground', 'url': 'https://tocqidianunderground.blogspot.com/', 'searchable': False, 'language': 'en'},
    {'id': 'xperimentalhamid', 'name': 'Xperimentalhamid', 'url': 'https://xperimentalhamid.com/', 'searchable': True, 'language': 'en'},
    {'id': 'ebotnovel', 'name': 'Ebotnovel', 'url': 'https://ebotnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'exiledrebels', 'name': 'Exiledrebels', 'url': 'https://exiledrebelsscanlations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'eatapplepies', 'name': 'Eatapplepies', 'url': 'https://eatapplepies.com/', 'searchable': True, 'language': 'en'},
    {'id': 'bednovel', 'name': 'Bednovel', 'url': 'https://bednovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'babelnovel-2', 'name': 'Babelnovel (babelnovel.com)', 'url': 'https://babelnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'babelnovel', 'name': 'Babelnovel (api.babelnovel.com)', 'url': 'https://api.babelnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'bato-2', 'name': 'Bato (battwo.com)', 'url': 'https://battwo.com/', 'searchable': True, 'language': 'en'},
    {'id': 'bato-5', 'name': 'Bato (mto.to)', 'url': 'https://mto.to/', 'searchable': True, 'language': 'en'},
    {'id': 'bato-3', 'name': 'Bato (dto.to)', 'url': 'https://dto.to/', 'searchable': True, 'language': 'en'},
    {'id': 'bato-6', 'name': 'Bato (wto.to)', 'url': 'https://wto.to/', 'searchable': True, 'language': 'en'},
    {'id': 'bato', 'name': 'Bato (batotwo.com)', 'url': 'https://batotwo.com/', 'searchable': True, 'language': 'en'},
    {'id': 'bato-4', 'name': 'Bato (hto.to)', 'url': 'https://hto.to/', 'searchable': True, 'language': 'en'},
    {'id': 'booknet', 'name': 'Booknet', 'url': 'https://booknet.com/', 'searchable': False, 'language': 'en'},
    {'id': 'bakapervert', 'name': 'Bakapervert', 'url': 'https://bakapervert.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'knoxt', 'name': 'Knoxt', 'url': 'https://knoxt.space/', 'searchable': False, 'language': 'en'},
    {'id': 'kinkytranslations', 'name': 'Kinkytranslations', 'url': 'https://kinkytranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'kissmanga', 'name': 'Kissmanga', 'url': 'https://kissmanga.in/', 'searchable': False, 'language': 'en'},
    {'id': 'kaoritranslation', 'name': 'Kaoritranslation', 'url': 'https://kaoritranslation.blogspot.com/', 'searchable': True, 'language': 'en'},
    {'id': 'konkon', 'name': 'Konkon', 'url': 'https://konkon.ink/', 'searchable': False, 'language': 'en'},
    {'id': 'katreadingcafe', 'name': 'Katreadingcafe', 'url': 'https://katreadingcafe.com/', 'searchable': False, 'language': 'en'},
    {'id': 'kitenovel', 'name': 'Kitenovel', 'url': 'https://www.kitenovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'leafstudio', 'name': 'Leafstudio', 'url': 'https://leafstudio.site/', 'searchable': False, 'language': 'en'},
    {'id': 'ladybirdtrans', 'name': 'Ladybirdtrans', 'url': 'https://lazybirdtranslations.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'lightnovelreader-2', 'name': 'Lightnovelreader (www.lightnovelreader.me)', 'url': 'https://www.lightnovelreader.me/', 'searchable': False, 'language': 'en'},
    {'id': 'lightnovelreader-3', 'name': 'Lightnovelreader (www.lnreader.org)', 'url': 'https://www.lnreader.org/', 'searchable': False, 'language': 'en'},
    {'id': 'lightnovelreader', 'name': 'Lightnovelreader (readlightnovel.online)', 'url': 'http://readlightnovel.online/', 'searchable': False, 'language': 'en'},
    {'id': 'lightnovelworld', 'name': 'Lightnovelworld', 'url': 'https://lightnovel.world/', 'searchable': False, 'language': 'en'},
    {'id': 'librarynovel', 'name': 'Librarynovel', 'url': 'https://librarynovel.com/', 'searchable': True, 'language': 'en'},
    {'id': 'libread_org', 'name': 'Libread Org', 'url': 'https://libread.org/', 'searchable': False, 'language': 'en'},
    {'id': 'lightnovelme', 'name': 'Lightnovelme', 'url': 'http://lightnovels.live/', 'searchable': False, 'language': 'en'},
    {'id': 'literotica', 'name': 'Literotica', 'url': 'https://www.literotica.com/', 'searchable': False, 'language': 'en'},
    {'id': 'ladasblmtl', 'name': 'Ladasblmtl', 'url': 'https://ladasblmtl.blogspot.com/', 'searchable': True, 'language': 'en'},
    {'id': 'lightnovelpuborg', 'name': 'Lightnovelpuborg', 'url': 'https://www.lightnovelpub.org/', 'searchable': True, 'language': 'en'},
    {'id': 'lemontree', 'name': 'Lemontree', 'url': 'https://lemontreetranslations.wordpress.com/', 'searchable': False, 'language': 'en'},
    {'id': 'lazygirltranslations', 'name': 'Lazygirltranslations', 'url': 'https://lazygirltranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'lnmtl', 'name': 'Lnmtl', 'url': 'https://lnmtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'libread_com', 'name': 'Libread Com', 'url': 'https://libread.com/', 'searchable': False, 'language': 'en'},
    {'id': 'lightnovelheaven', 'name': 'Lightnovelheaven', 'url': 'https://lightnovelheaven.com/', 'searchable': True, 'language': 'en'},
    {'id': 'lightnovetrans', 'name': 'Lightnovetrans', 'url': 'https://lightnovelstranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'peachpitting', 'name': 'Peachpitting', 'url': 'https://peachpitting.com/', 'searchable': False, 'language': 'en'},
    {'id': 'pianmanga', 'name': 'Pianmanga', 'url': 'https://pianmanga.com/', 'searchable': False, 'language': 'en'},
    {'id': 'pandamanga', 'name': 'Pandamanga', 'url': 'https://www.pandamanga.xyz/', 'searchable': False, 'language': 'en'},
    {'id': 'puretl', 'name': 'Puretl', 'url': 'https://puretl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'pandanovelco', 'name': 'Pandanovelco', 'url': 'https://pandanovel.co/', 'searchable': False, 'language': 'en'},
    {'id': 'penguinsquad', 'name': 'Penguinsquad', 'url': 'https://penguin-squad.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiaonline', 'name': 'Wuxiaonline', 'url': 'https://wuxiaworld.online/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiamtl', 'name': 'Wuxiamtl', 'url': 'https://www.wuxiamtl.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxialeague', 'name': 'Wuxialeague', 'url': 'https://www.wuxialeague.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiaworldcom', 'name': 'Wuxiaworldcom', 'url': 'https://www.wuxiaworld.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiacity', 'name': 'Wuxiacity', 'url': 'https://wuxia.city/', 'searchable': False, 'language': 'en'},
    {'id': 'wondernovels', 'name': 'Wondernovels', 'url': 'https://wondernovels.com/', 'searchable': True, 'language': 'en'},
    {'id': 'wujizun', 'name': 'Wujizun', 'url': 'https://wujizun.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiaworldio', 'name': 'Wuxiaworldio', 'url': 'https://wuxiaworld.name/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiaclick', 'name': 'Wuxiaclick', 'url': 'https://wuxia.click/', 'searchable': False, 'language': 'en'},
    {'id': 'wordexcerpt', 'name': 'Wordexcerpt', 'url': 'https://wordexcerpt.com/', 'searchable': False, 'language': 'en'},
    {'id': 'webnovelpub', 'name': 'Webnovelpub', 'url': 'https://www.webnovelpub.com/', 'searchable': False, 'language': 'en'},
    {'id': 'whitemoonlightnovels', 'name': 'Whitemoonlightnovels', 'url': 'https://whitemoonlightnovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wanderinginn', 'name': 'Wanderinginn', 'url': 'https://wanderinginn.com/', 'searchable': False, 'language': 'en'},
    {'id': 'webtoon', 'name': 'Webtoon', 'url': 'https://www.webtoons.com/', 'searchable': False, 'language': 'en'},
    {'id': 'webnovelonlinecom', 'name': 'Webnovelonlinecom', 'url': 'https://webnovelonline.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiabox', 'name': 'Wuxiabox', 'url': 'https://www.wuxiabox.com/', 'searchable': False, 'language': 'en'},
    {'id': 'webnovel', 'name': 'Webnovel (m.webnovel.com)', 'url': 'https://m.webnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'webnovel-2', 'name': 'Webnovel (www.webnovel.com)', 'url': 'https://www.webnovel.com/', 'searchable': False, 'language': 'en'},
    {'id': 'whatsawhizzerwebnovels', 'name': 'Whatsawhizzerwebnovels', 'url': 'https://whatsawhizzerwebnovels.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiapub', 'name': 'Wuxiapub', 'url': 'https://www.wuxiapub.com/', 'searchable': False, 'language': 'en'},
    {'id': 'woopread', 'name': 'Woopread', 'url': 'https://woopread.com/', 'searchable': True, 'language': 'en'},
    {'id': 'wuxiablog', 'name': 'Wuxiablog', 'url': 'https://www.wuxia.blog/', 'searchable': False, 'language': 'en'},
    {'id': 'wordrain', 'name': 'Wordrain', 'url': 'https://wordrain69.com/', 'searchable': False, 'language': 'en'},
    {'id': 'webnoveltranslations', 'name': 'Webnoveltranslations', 'url': 'https://webnoveltranslations.com/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiaworldsite', 'name': 'Wuxiaworldsite', 'url': 'https://wuxiaworld.site/', 'searchable': False, 'language': 'en'},
    {'id': 'wuxiaspot', 'name': 'Wuxiaspot', 'url': 'https://www.wuxiaspot.com/', 'searchable': False, 'language': 'en'},
]


@app.on_event("startup")
def cleanup_stale_jobs():
    for job in load_jobs()["jobs"]:
        if job["status"] not in ("running", "queued", "interrupted"):
            continue
        if job["status"] in ("running", "queued"):
            update_job(job["id"], status="interrupted",
                       log=(job.get("log") or "") +
                           "\n[server restarted — crawl interrupted]")
        requeue_interrupted_job(job["id"])


def requeue_interrupted_job(job_id: str):
    job = get_job(job_id)
    if not job or job["status"] != "interrupted":
        return
    cap = MAX_RESUME_ATTEMPTS
    count = job.get("resume_count") or 0
    if count >= cap:
        update_job(job_id, status="failed", finished=time.time(),
                   log=(job.get("log") or "") +
                       f"\n[resume cap reached: {count}/{cap} attempts used — "
                       f"job failed; chapter cache kept at {WORK / job_id}]")
        return
    sid = job.get("source") or source_id_for_url(job.get("url", ""))
    if sid and source_health().get(sid):
        update_job(job_id, status="failed", finished=time.time(),
                   fail_reason="source_unhealthy",
                   log=(job.get("log") or "") +
                       f"\n[source '{sid}' is unhealthy — not resuming. "
                       f"{alternates_note(sid)}]")
        return
    update_job(job_id, status="queued", resume_count=count + 1,
               log=(job.get("log") or "") +
                   f"\n[re-queued with --resume: attempt {count + 1}/{cap}]")
    Thread(target=run_job, args=(job_id,), kwargs={"resume": True},
           daemon=True).start()


@app.middleware("http")
async def head_support(request: Request, call_next):
    """KOReader probes catalogs with HEAD; answer like GET minus the body."""
    if request.method == "HEAD":
        request.scope["method"] = "GET"
        response = await call_next(request)
        headers = {k: v for k, v in response.headers.items()
                   if k.lower() not in ("content-length", "content-encoding",
                                        "transfer-encoding")}
        return Response(content=b"", status_code=response.status_code,
                        headers=headers, media_type=response.media_type)
    return await call_next(request)


# ---------------------------------------------------------------- jobs store

def load_jobs() -> dict:
    try:
        text = JOBS_FILE.read_text()
    except FileNotFoundError:
        return {"jobs": []}
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{JOBS_FILE} is corrupt ({exc}); left in place for inspection"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("jobs"), list):
        raise RuntimeError(
            f"{JOBS_FILE} has an unexpected shape; left in place for inspection")
    return data


def save_jobs(data: dict):
    with JOBS_LOCK:
        tmp = JOBS_FILE.parent / (JOBS_FILE.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, JOBS_FILE)


def mutate_jobs(mutate):
    with JOBS_LOCK:
        data = load_jobs()
        result = mutate(data)
        save_jobs(data)
        return result


def add_job(url: str, title: str = "", novel_id: str = "") -> dict:
    job = {
        "id": uuid.uuid4().hex[:12],
        "url": url,
        "title": title or url,
        "novel_id": novel_id,
        "status": "queued",
        "created": time.time(),
        "finished": None,
        "log": "",
        "resume_count": 0,
        "source": source_id_for_url(url),
    }

    def _append(data):
        data["jobs"].append(job)

    mutate_jobs(_append)
    if job["source"] and source_health().get(job["source"]):
        update_job(job["id"], status="failed", finished=time.time(),
                   fail_reason="source_unhealthy",
                   log=f"source '{job['source']}' is unhealthy (recent crawls "
                       f"failed against it) — not starting a new crawl. "
                       f"{alternates_note(job['source'])}")
        return get_job(job["id"])
    Thread(target=run_job, args=(job["id"],), daemon=True).start()
    return job


def get_job(job_id: str) -> dict | None:
    return next((j for j in load_jobs()["jobs"] if j["id"] == job_id), None)


JOB_TRANSITIONS = {
    "queued": {"running", "interrupted", "failed"},
    "running": {"done", "failed", "interrupted", "paused"},
    "paused": {"running", "failed"},
    "interrupted": {"queued", "failed"},
    "done": set(),
    "failed": set(),
}


def update_job(job_id: str, status: str | None = None, **fields):
    def _update(data):
        for j in data["jobs"]:
            if j["id"] == job_id:
                if status is not None and status != j["status"]:
                    if status not in JOB_TRANSITIONS.get(j["status"], set()):
                        raise ValueError(
                            f"invalid job status transition: {j['status']} -> {status}")
                    j["status"] = status
                j.update(fields)
                return j
        return None

    return mutate_jobs(_update)


def source_id_for_url(url: str) -> str | None:
    host = urlparse(url).netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    for s in SOURCES:
        source_host = urlparse(s["url"]).netloc.lower().split(":")[0]
        if source_host.startswith("www."):
            source_host = source_host[4:]
        if host == source_host or host.endswith("." + source_host):
            return s["id"]
    return None


def alternates_note(sid: str) -> str:
    alternates = [s["id"] for s in SOURCES
                  if s["id"] != sid and s.get("searchable")][:3]
    return "Try alternates: " + ", ".join(alternates) + "."


SOURCE_ERROR_SIGNATURES = ("404", "not found", "no chapters",
                           "failed to fetch", "failed to retrieve")


def classify_failure(log_text: str) -> str:
    text = (log_text or "").lower()
    if any(sig in text for sig in SOURCE_ERROR_SIGNATURES):
        return "source_error"
    return "error"


def source_health() -> dict:
    latest = {}
    for j in load_jobs()["jobs"]:
        if j["status"] not in ("done", "failed"):
            continue
        if j.get("fail_reason") == "source_unhealthy":
            continue
        sid = j.get("source") or source_id_for_url(j.get("url", ""))
        if not sid:
            continue
        finished = j.get("finished") or 0
        if sid not in latest or finished >= (latest[sid].get("finished") or 0):
            latest[sid] = j
    now = time.time()
    health = {}
    for sid, j in latest.items():
        if j["status"] == "done":
            health[sid] = False
            continue
        reason = j.get("fail_reason") or classify_failure(j.get("log") or "")
        health[sid] = (reason == "source_error"
                       and now - (j.get("finished") or 0) < SOURCE_COOLDOWN)
    return health


# ------------------------------------------------------- settings & FlareSolverr

SETTINGS_FILE = DATA / "settings.json"
FLARESOLVERR_DEFAULTS = {"enabled": False, "host": "192.168.1.50", "port": 8191}
FLARESOLVERR_MAX_ATTEMPTS = 4
FLARESOLVERR_TEST_TIMEOUT = 10
FLARESOLVERR_RPC_TIMEOUT = 120

FLARESOLVERR_SHIM = '''
import json
import os
from scraper import Scraper

_origin_init = Scraper.__init__

def _seeded_init(self, *args, **kwargs):
    _origin_init(self, *args, **kwargs)
    path = os.environ.get("NBR_FLARECOOKIES")
    if path and os.path.isfile(path):
        with open(path) as fh:
            for cookie in json.load(fh):
                try:
                    self.set_cookie(cookie["name"], cookie["value"],
                                    domain=cookie.get("domain") or "")
                except Exception:
                    pass

Scraper.__init__ = _seeded_init
'''


def _read_stored_settings() -> dict:
    try:
        data = json.loads(SETTINGS_FILE.read_text())
    except FileNotFoundError:
        return {}
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"{SETTINGS_FILE} is corrupt ({exc}); left in place for inspection"
        ) from exc
    if not isinstance(data, dict) or not isinstance(data.get("flaresolverr"), dict):
        raise RuntimeError(
            f"{SETTINGS_FILE} has an unexpected shape; left in place for inspection")
    return data["flaresolverr"]


def load_settings() -> dict:
    stored = _read_stored_settings()
    fs = dict(FLARESOLVERR_DEFAULTS)
    for key in ("enabled", "host", "port"):
        if key in stored:
            fs[key] = stored[key]
    env_enabled = os.environ.get("NBR_FLARESOLVERR_ENABLED")
    if env_enabled is not None:
        fs["enabled"] = env_enabled.strip().lower() in ("1", "true", "yes", "on")
    if os.environ.get("NBR_FLARESOLVERR_HOST"):
        fs["host"] = os.environ["NBR_FLARESOLVERR_HOST"]
    if os.environ.get("NBR_FLARESOLVERR_PORT"):
        fs["port"] = int(os.environ["NBR_FLARESOLVERR_PORT"])
    return {"flaresolverr": {**fs, "status": stored.get("status") or "unknown"}}


def save_settings(flaresolverr: dict):
    tmp = SETTINGS_FILE.parent / (SETTINGS_FILE.name + ".tmp")
    tmp.write_text(json.dumps({"flaresolverr": flaresolverr}, indent=2))
    os.replace(tmp, SETTINGS_FILE)


def flaresolverr_rpc(fs: dict, payload: dict, timeout: float) -> dict:
    request = urllib.request.Request(
        f"http://{fs['host']}:{fs['port']}/v1",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        return json.loads(response.read().decode())


def flaresolverr_best_effort(fs: dict, payload: dict, timeout: float) -> dict:
    try:
        return flaresolverr_rpc(fs, payload, timeout)
    except Exception:
        return {}


def _remaining(deadline: float) -> float:
    return max(0.1, deadline - time.monotonic())


def flaresolverr_test(fs: dict) -> str:
    deadline = time.monotonic() + FLARESOLVERR_TEST_TIMEOUT
    session = "novel-bridge-test"
    try:
        data = flaresolverr_rpc(
            fs, {"cmd": "request.get", "url": "https://example.com/",
                 "maxTimeout": 60000, "session": session},
            timeout=_remaining(deadline))
    except Exception as exc:
        flaresolverr_best_effort(
            fs, {"cmd": "sessions.destroy", "session": session},
            timeout=_remaining(deadline))
        return f"error: {type(exc).__name__}: {exc}"
    solution = data.get("solution") or {}
    if data.get("status") == "ok" and solution.get("response"):
        return "ok"
    reason = data.get("message") or solution.get("status") or "unexpected response"
    return f"error: {reason}"


def flaresolverr_solve(fs: dict, url: str, session: str) -> list:
    last_error = "unknown error"
    for attempt in range(1, FLARESOLVERR_MAX_ATTEMPTS + 1):
        try:
            data = flaresolverr_rpc(
                fs, {"cmd": "request.get", "url": url, "maxTimeout": 60000,
                     "session": session},
                timeout=FLARESOLVERR_RPC_TIMEOUT)
            solution = data.get("solution") or {}
            if data.get("status") == "ok" and solution.get("status") == 200:
                return solution.get("cookies") or []
            last_error = str(data.get("message") or solution.get("status"))
        except Exception as exc:
            last_error = f"{type(exc).__name__}: {exc}"
        if attempt < FLARESOLVERR_MAX_ATTEMPTS:
            flaresolverr_best_effort(
                fs, {"cmd": "sessions.destroy", "session": session}, timeout=15)
            time.sleep(3 * attempt)
    raise RuntimeError(
        f"FlareSolverr could not solve {url} after "
        f"{FLARESOLVERR_MAX_ATTEMPTS} attempts: {last_error}")


def write_flaresolverr_shim(run_dir: Path, cookies: list) -> tuple:
    shim_dir = run_dir / ".nbr-flaresolverr"
    shim_dir.mkdir(parents=True, exist_ok=True)
    (shim_dir / "sitecustomize.py").write_text(FLARESOLVERR_SHIM)
    cookies_file = run_dir / ".nbr-flaresolverr-cookies.json"
    cookies_file.write_text(json.dumps(cookies))
    return shim_dir, cookies_file


# ------------------------------------------------------------------- crawler

CRAWLER_BOOTSTRAP = '''
import json
import os
import sys

open(sys.argv[1], "w").write(str(os.getpid()))
try:
    with open(os.path.join(os.environ.get("NBR_DATA", "/data"), "jobs.json")) as fh:
        jobs = json.load(fh).get("jobs", [])
    job_id = os.path.basename(os.path.dirname(sys.argv[1]))
    status = next((j["status"] for j in jobs if j["id"] == job_id), None)
except Exception:
    status = None
if status == "paused":
    sys.exit(0)
os.execvp(sys.argv[2], sys.argv[2:])
'''


def paused_or_gone(job_id: str) -> bool:
    job = get_job(job_id)
    return job is None or job["status"] == "paused"


def abort_launch_if_paused(job_id: str, phase: str) -> bool:
    """Honor pause intent recorded before or during pre-launch; True means do not launch."""
    if not paused_or_gone(job_id):
        return False
    job = get_job(job_id)
    if job is not None:
        update_job(job_id, log=(job.get("log") or "")+
                   f"\n[pause honored {phase} — crawler not launched; chapter cache kept]")
    return True


def _crawler_cmdline(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as fh:
            return fh.read().replace(b"\x00", b" ").decode("utf-8", "replace")
    except OSError:
        pass
    try:
        proc = subprocess.Popen(["ps", "-p", str(pid), "-o", "command="],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                text=True)
        out, _ = proc.communicate(timeout=5)
        return (out or "").strip()
    except Exception:
        return ""


def terminate_crawler(job_id: str) -> bool:
    pidfile = WORK / job_id / ".crawler.pid"
    try:
        pid = int(pidfile.read_text().strip())
    except (FileNotFoundError, ValueError):
        return False
    pidfile.unlink(missing_ok=True)
    if "lncrawl" not in _crawler_cmdline(pid):
        job = get_job(job_id)
        if job is not None:
            update_job(job_id, log=(job.get("log") or "") +
                       f"\n[pause: pid {pid} failed the crawler identity check — kill refused]")
        return False
    try:
        os.killpg(pid, signal.SIGTERM)
        return True
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False


# lncrawl 4.14.0 derives the novelbuddy API slug from the *first* path segment
# (sources/en/n/novelbuddy.py), so a /titles/<id>-<slug> URL makes it ask for
# by-slug/titles and 404 — every novelbuddy crawl dies with source_error. The
# site serves the bare slug and redirects to the canonical page, so strip the
# /titles/ prefix at crawl time. Upstream still has the bug; /titles/ paths
# always carry an id, which makes splitting on the first "-" unambiguous.
NOVELBUDDY_HOSTS = ("novelbuddy.me", "novelbuddy.io", "novelbuddy.com")


def crawl_url(url: str) -> str:
    parts = urlparse(url)
    host = parts.netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    if host not in NOVELBUDDY_HOSTS:
        return url
    segments = parts.path.strip("/").split("/")
    if len(segments) != 2 or segments[0] != "titles":
        return url
    title_id, sep, slug = segments[1].partition("-")
    if not sep or not title_id or not slug:
        return url
    return parts._replace(path="/" + slug, fragment="").geturl()


def run_job(job_id: str, resume: bool = False):
    job = get_job(job_id)
    if not job:
        return
    url, novel_id = job["url"], job.get("novel_id", "")
    run_dir = WORK / job_id
    run_dir.mkdir(parents=True, exist_ok=True)
    if resume:
        update_job(job_id, status="running",
                   log=f"resuming crawl with --resume (attempt "
                       f"{job.get('resume_count') or 0}/{MAX_RESUME_ATTEMPTS})…")
    else:
        update_job(job_id, status="running", log="starting crawler…")

    cmd = [os.environ.get("PYTHON", sys_python()), "-m", "lncrawl",
           "crawl", crawl_url(url), "--noin", "--all", "--format", "epub"]
    if resume:
        cmd.append("--resume")
    rate = float(os.environ.get("NBR_RATE_LIMIT", "0") or 0)
    if rate > 0:
        cmd += ["--rate-limit", str(rate)]
    # lncrawl writes to $HOME/.lncrawl; pin HOME to the job dir so the
    # sweep below finds the artifacts and nothing leaks outside /data.
    env = dict(os.environ, HOME=str(run_dir))
    # keep user site-packages reachable after the HOME change (pip --user installs)
    import site
    env["PYTHONPATH"] = os.pathsep.join(
        p for p in [env.get("PYTHONPATH", ""), site.getusersitepackages()]
        if p)
    flaresolverr = load_settings()["flaresolverr"]
    if flaresolverr["enabled"]:
        try:
            cookies = flaresolverr_solve(flaresolverr, url, f"nbr-{job_id}")
        except RuntimeError as exc:
            update_job(job_id, status="failed", finished=time.time(),
                       fail_reason="error",
                       log=f"{exc}\nchapter cache kept at {run_dir}")
            return
        if abort_launch_if_paused(job_id, "during the FlareSolverr pre-solve"):
            return
        shim_dir, cookies_file = write_flaresolverr_shim(run_dir, cookies)
        env["PYTHONPATH"] = str(shim_dir) + os.pathsep + env["PYTHONPATH"]
        env["NBR_FLARECOOKIES"] = str(cookies_file)
    timeout = int(os.environ.get("NBR_CRAWL_TIMEOUT", 3600))
    pidfile = run_dir / ".crawler.pid"
    launch = [cmd[0], "-c", CRAWLER_BOOTSTRAP, str(pidfile)] + cmd
    if abort_launch_if_paused(job_id, "before crawler launch"):
        return
    try:
        proc = subprocess.run(launch, cwd=run_dir, capture_output=True, text=True,
                             env=env, timeout=timeout, start_new_session=True)
        log = (proc.stdout or "") + "\n" + (proc.stderr or "")
        update_job(job_id, log=log[-4000:])
    except subprocess.TimeoutExpired:
        if paused_or_gone(job_id):
            return
        current = get_job(job_id) or {}
        count = current.get("resume_count") or 0
        update_job(job_id, status="interrupted", fail_reason="timeout",
                   log=(current.get("log") or "") +
                       f"\ncrawl timed out after {timeout}s — job interrupted; "
                       f"chapter cache preserved at {run_dir} "
                       f"(resume_count {count}/{MAX_RESUME_ATTEMPTS})")
        requeue_interrupted_job(job_id)
        return
    except Exception as exc:
        if paused_or_gone(job_id):
            return
        update_job(job_id, status="failed", finished=time.time(),
                   fail_reason="error",
                   log=f"{exc}\nchapter cache kept at {run_dir}")
        return
    finally:
        pidfile.unlink(missing_ok=True)
    if paused_or_gone(job_id):
        return

    epubs = sorted(run_dir.rglob("*.epub"))
    if not epubs:
        previous = (get_job(job_id) or {}).get("log", "")
        reason = classify_failure(previous)
        sid = job.get("source") or source_id_for_url(url)
        note = (f"source '{sid}' appears broken. {alternates_note(sid)}"
                if reason == "source_error" and sid else "")
        update_job(job_id, status="failed", finished=time.time(),
                   fail_reason=reason,
                   log=f"no EPUB produced. {note}\n{previous}")
        return

    # Move newest EPUB into library; keep only one file per job.
    target = LIBRARY / sanitize(epubs[-1].name)
    if target.exists():
        target.unlink()
    shutil.move(str(epubs[-1]), target)
    title = epub_title(target) or job["title"]
    update_job(job_id, status="done", finished=time.time(),
               title=title, file=target.name)
    shutil.rmtree(run_dir, ignore_errors=True)


def sys_python() -> str:
    import sys
    return sys.executable or "python3"


def sanitize(name: str) -> str:
    name = re.sub(r"[^\w\-. ()\[\]]+", "_", name).strip()
    return name or "novel.epub"


def _epub_opf(path: Path) -> str:
    try:
        with zipfile.ZipFile(path) as z:
            meta = z.read("META-INF/container.xml").decode("utf-8", "ignore")
            opf_path = re.search(r"full-path=['\"]([^'\"]+)", meta).group(1)
            return z.read(opf_path).decode("utf-8", "ignore")
    except Exception:
        return ""


def _dc_field(opf: str, field: str) -> str:
    m = re.search(rf"<dc:{field}[^>]*>(.*?)</dc:{field}>", opf, re.S)
    if not m:
        return ""
    value = html.unescape(m.group(1)).strip()
    return re.sub(r"[\x00-\x1f\x7f-\x9f]+", "", value).strip()


def epub_title(path: Path) -> str:
    return _dc_field(_epub_opf(path), "title")


def epub_creator(path: Path) -> str:
    return _dc_field(_epub_opf(path), "creator")


METADATA_FILE = LIBRARY / ".metadata.json"
METADATA_LOCK = RLock()


def load_metadata() -> dict:
    try:
        data = json.loads(METADATA_FILE.read_text())
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_metadata(data: dict):
    with METADATA_LOCK:
        tmp = METADATA_FILE.parent / (METADATA_FILE.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2))
        os.replace(tmp, METADATA_FILE)


def mutate_metadata(mutate):
    with METADATA_LOCK:
        data = load_metadata()
        result = mutate(data)
        save_metadata(data)
        return result


def library_books() -> list[dict]:
    overrides = load_metadata()
    books = []
    for f in sorted(LIBRARY.glob("*.epub"), key=lambda p: p.stat().st_mtime,
                     reverse=True):
        meta = overrides.get(sanitize(f.name))
        if not isinstance(meta, dict):
            meta = {}
        opf = _epub_opf(f)
        books.append({"name": f.name,
                      "title": (meta.get("title") or _dc_field(opf, "title")
                                or f.stem),
                      "author": (meta.get("author")
                                 or _dc_field(opf, "creator") or None),
                      "size": f.stat().st_size,
                      "mtime": f.stat().st_mtime})
    return books


def search_sources(query: str, src: str = "") -> list[dict]:
    """Run `lncrawl search` and parse its output for candidate novels."""
    cmd = [os.environ.get("PYTHON", sys_python()), "-m", "lncrawl",
           "search", query]
    if src:
        cmd += ["--source", src]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        out = proc.stdout or ""
    except Exception:
        return []
    results, seen = [], set()
    # lncrawl search prints blocks like:
    #   Absolute Regression  (3 results)
    #     https://novelbuddy.com/titles/yDEwea8m-absolute-regression
    #       ongoing
    title = None
    for line in out.splitlines():
        t = re.match(r"\s*📖\s*(.+?)\s*\((\d+) results?\)", line)
        if t:
            title = t.group(1).strip()
            continue
        u = re.match(r"\s*➡\s*(https?://\S+)", line)
        if u and title:
            url = u.group(1).rstrip()
            host = urlparse(url).netloc
            if title.lower() in seen:
                continue  # first mirror is enough
            seen.add(title.lower())
            results.append({"title": title, "source": host, "url": url})
    return results[:25]


# ------------------------------------------------------------------- OPDS

OPDS_TYPE = "application/atom+xml;profile=opds-catalog;kind=acquisition"
SEARCH_TYPE = "application/opensearchdescription+xml"

BASE = os.environ.get("NBR_BASE_URL", "")  # e.g. http://192.168.1.50:8765


def base_url(request: Request) -> str:
    if BASE:
        return BASE.rstrip("/")
    host = request.headers.get("host", "localhost:8765")
    return f"http://{host}"


def opds_root(b: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
  <id>urn:nbr:root</id>
  <title>Novels</title>
  <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
  <link rel="self" href="{b}/opds" type="{OPDS_TYPE}"/>
  <link rel="search" href="{b}/opds/search-desc" type="{SEARCH_TYPE}"/>
  <entry>
    <id>urn:nbr:all</id>
    <title>All novels</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
    <link rel="subsection" href="{b}/opds/all" type="{OPDS_TYPE}"/>
    <content type="text">Browse downloaded novels</content>
  </entry>
  <entry>
    <id>urn:nbr:sources</id>
    <title>Sources (browse providers)</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
    <link rel="subsection" href="{b}/opds/sources" type="{OPDS_TYPE}"/>
    <content type="text">QuickNovel-style provider list: tap a provider, then search inside it</content>
  </entry>
  <entry>
    <id>urn:nbr:manage</id>
    <title>Delete books</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
    <link rel="subsection" href="{b}/opds/manage" type="{OPDS_TYPE}"/>
    <content type="text">Tap a book here to delete it from the server</content>
  </entry>
  <entry>
    <id>urn:nbr:jobs</id>
    <title>Downloads in progress</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
    <link rel="subsection" href="{b}/opds/jobs" type="{OPDS_TYPE}"/>
    <content type="text">Check crawl status</content>
  </entry>
</feed>"""


def opds_entry_for_book(b: str, book: dict) -> str:
    href = f"{b}/epub/{quote(book['name'])}"
    updated = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(book['mtime']))
    author = (f"\n    <author><name>{escape(book['author'])}</name></author>"
              if book.get("author") else "")
    return f"""  <entry>
    <id>urn:nbr:book:{escape(book['name'])}</id>
    <title>{escape(book['title'])}</title>{author}
    <updated>{updated}</updated>
    <content type="text">{escape(book['name'])}</content>
    <link rel="http://opds-spec.org/image" href="{href}" type="image/png"/>
    <link rel="http://opds-spec.org/acquisition" href="{href}" type="application/epub+zip"/>
  </entry>"""


def opds_all(b: str) -> str:
    entries = "\n".join(opds_entry_for_book(b, x) for x in library_books())
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>urn:nbr:all</id>
  <title>All novels</title>
  <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
  <link rel="self" href="{b}/opds/all" type="{OPDS_TYPE}"/>
{entries}
</feed>"""


def opds_jobs(b: str) -> str:
    rows = [j for j in load_jobs()["jobs"][-50:]][::-1]
    entries = []
    for j in rows:
        progress = job_progress(j["id"])
        chapters = (f" — {progress['chapters_done']} chapters cached"
                    if progress["chapters_done"] else "")
        entries.append(f"""  <entry>
    <id>urn:nbr:job:{j['id']}</id>
    <title>{escape(j['title'][:80])} [{j['status']}]</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(j['created']))}</updated>
    <content type="text">{escape(j['url'])}{escape(chapters)}</content>
  </entry>""")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>urn:nbr:jobs</id>
  <title>Downloads in progress</title>
  <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
  <link rel="self" href="{b}/opds/jobs" type="{OPDS_TYPE}"/>
{chr(10).join(entries)}
</feed>"""


def opds_search_desc(b: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">
  <ShortName>Novels</ShortName>
  <Description>Search novel sources, then pick a result to download</Description>
  <InputEncoding>UTF-8</InputEncoding>
  <OutputEncoding>UTF-8</OutputEncoding>
  <Url type="{OPDS_TYPE}" template="{b}/opds/search?q={{searchTerms}}"/>
</OpenSearchDescription>"""


def queued_placeholder_epub(title: str, url: str) -> bytes:
    """A tiny valid EPUB returned when the user picks a search result,
    confirming the crawl was queued. The real EPUB appears in the catalog."""
    ident = uuid.uuid4().hex
    chapters = (
        f"<h1>Queued: {escape(title)}</h1>"
        f"<p>The crawler is now downloading this novel.</p>"
        f"<p>Source: {escape(url)}</p>"
        f"<p>Open the catalog again in a few minutes (or use the "
        f"&#8220;Downloads in progress&#8221; section) and the finished "
        f"EPUB will be listed under &#8220;All novels&#8221;. "
        f"Long novels can take a while.</p>"
    )
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/" xmlns:opf="http://www.idpf.org/2007/opf">
    <dc:title>{escape(title)}</dc:title>
    <dc:creator>novel-bridge</dc:creator>
    <dc:language>en</dc:language>
    <dc:identifier id="id">urn:uuid:{ident}</dc:identifier>
  </metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx"><itemref idref="c1"/></spine>
</package>"""
    ncx = f"""<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head/>
  <docTemplate><navMap><navPoint id="n1" playOrder="1"><navLabel><text>Queued</text></navLabel><content src="c1.xhtml"/></navPoint></navMap></docTemplate>
</ncx>"""
    page = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Queued</title></head>
<body>{chapters}</body></html>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/toc.ncx", ncx)
        z.writestr("OEBPS/c1.xhtml", page)
    return buf.getvalue()


@app.get("/opds", response_class=Response)
def opds(request: Request):
    return Response(opds_root(base_url(request)), media_type=OPDS_TYPE)


@app.get("/opds/all", response_class=Response)
def opds_all_route(request: Request):
    return Response(opds_all(base_url(request)), media_type=OPDS_TYPE)


@app.get("/opds/jobs", response_class=Response)
def opds_jobs_route(request: Request):
    return Response(opds_jobs(base_url(request)), media_type=OPDS_TYPE)


@app.get("/opds/search-desc", response_class=Response)
def opds_search_desc_route(request: Request):
    return Response(opds_search_desc(base_url(request)), media_type=SEARCH_TYPE)


@app.get("/opds/search", response_class=Response)
def opds_search_route(request: Request, q: str = "", src: str = ""):
    b = base_url(request)
    q = unquote(q).strip()
    if q.startswith("http://") or q.startswith("https://"):
        add_job(q, title=q)
        placeholder = queued_placeholder_epub(q, q)
        return Response(placeholder, media_type="application/epub+zip",
                        headers={"Content-Disposition":
                                 'attachment; filename="queued.epub"'})

    results = search_sources(q, src=src)
    entries = []
    for r in results:
        href = f"{b}/opds/queue?url={quote(r['url'])}&title={quote(r['title'])}"
        entries.append(f"""  <entry>
    <id>urn:nbr:search:{escape(r['url'])}</id>
    <title>{escape(r['title'])}</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
    <content type="text">from {escape(r['source'])} — tap to queue download</content>
    <link rel="http://opds-spec.org/acquisition" href="{href}" type="application/epub+zip"/>
  </entry>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>urn:nbr:search:{escape(q)}</id>
  <title>Search: {escape(q)}</title>
  <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
  <link rel="self" href="{b}/opds/search?q={quote(q)}" type="{OPDS_TYPE}"/>
{chr(10).join(entries)}
</feed>"""
    return Response(feed, media_type=OPDS_TYPE)


@app.get("/opds/queue", response_class=Response)
def opds_queue_route(url: str, title: str = ""):
    add_job(url, title=unquote(title) or url)
    return Response(queued_placeholder_epub(unquote(title) or url, url),
                    media_type="application/epub+zip",
                    headers={"Content-Disposition":
                             'attachment; filename="queued.epub"'})


# ------------------------------------------------------------------- sources

def source_by_id(sid: str) -> dict | None:
    return next((s for s in SOURCES if s["id"] == sid), None)


@app.get("/opds/sources", response_class=Response)
def opds_sources_route(request: Request):
    b = base_url(request)
    health = source_health()
    entries = []
    for s in SOURCES:
        hint = ("tap, then use search inside this provider"
                if s["searchable"] else
                "no title search — open catalog search and paste a novel URL from this site")
        unhealthy = " — recently failing" if health.get(s["id"]) else ""
        entries.append(f"""  <entry>
    <id>urn:nbr:src:{s['id']}</id>
    <title>{escape(s['name'])}</title>
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
    <link rel="subsection" href="{b}/opds/source/{s['id']}" type="{OPDS_TYPE}"/>
    <content type="text">{escape(s['url'])} — {escape(hint)}{unhealthy}</content>
  </entry>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>urn:nbr:sources</id>
  <title>Sources</title>
  <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
  <link rel="self" href="{b}/opds/sources" type="{OPDS_TYPE}"/>
{chr(10).join(entries)}
</feed>"""
    return Response(feed, media_type=OPDS_TYPE)


@app.get("/opds/source/{sid}", response_class=Response)
def opds_source_route(request: Request, sid: str):
    b = base_url(request)
    s = source_by_id(sid)
    if not s:
        return Response("unknown source", status_code=404)
    now = time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())
    if s["searchable"]:
        body = f"""  <link rel="search" href="{b}/opds/source/{sid}/search-desc" type="{SEARCH_TYPE}"/>
  <entry>
    <id>urn:nbr:src:{sid}:hint</id>
    <title>Tap the search icon, type a title</title>
    <updated>{now}</updated>
    <content type="text">Results come only from {escape(s['url'])}. Tap a result to queue the download.</content>
  </entry>"""
    else:
        body = f"""  <entry>
    <id>urn:nbr:src:{sid}:hint</id>
    <title>Paste a novel URL into catalog search</title>
    <updated>{now}</updated>
    <content type="text">{escape(s['name'])} has no title search. Go back to the catalog root, tap search and paste the full URL of the novel page, e.g. {escape(s['url'])}...</content>
  </entry>"""
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/">
  <id>urn:nbr:src:{sid}</id>
  <title>{escape(s['name'])}</title>
  <updated>{now}</updated>
  <link rel="self" href="{b}/opds/source/{sid}" type="{OPDS_TYPE}"/>
{body}
</feed>"""
    return Response(feed, media_type=OPDS_TYPE)


@app.get("/opds/source/{sid}/search-desc", response_class=Response)
def opds_source_search_desc_route(request: Request, sid: str):
    b = base_url(request)
    s = source_by_id(sid)
    if not s or not s["searchable"]:
        return Response("not searchable", status_code=404)
    domain = urlparse(s["url"]).netloc
    return Response(f"""<?xml version="1.0" encoding="UTF-8"?>
<OpenSearchDescription xmlns="http://a9.com/-/spec/opensearch/1.1/">
  <ShortName>{escape(s['name'][:16])}</ShortName>
  <Description>Search {escape(s['name'])}</Description>
  <InputEncoding>UTF-8</InputEncoding>
  <OutputEncoding>UTF-8</OutputEncoding>
  <Url type="{OPDS_TYPE}" template="{b}/opds/search?q={{searchTerms}}&amp;src={quote(domain)}"/>
</OpenSearchDescription>""", media_type=SEARCH_TYPE)


# ------------------------------------------------------------------- delete

def delete_book(name: str) -> bool:
    """Delete an EPUB from the library. Returns True if a file was removed."""
    requested = sanitize(unquote(name))
    target = LIBRARY / requested
    if not target.is_file() or target.suffix != ".epub":
        target = next((p for p in LIBRARY.glob("*.epub")
                       if sanitize(p.name) == requested), None)
    if not target:
        return False
    key = sanitize(target.name)
    target.unlink()
    drop_metadata_override(key)
    return True


def drop_metadata_override(key: str):
    if not METADATA_FILE.exists():
        return

    def _drop(data):
        data.pop(key, None)

    mutate_metadata(_drop)


def deleted_placeholder_epub(title: str, ok: bool) -> bytes:
    msg = (f"<h1>{'Deleted' if ok else 'Not found'}: {escape(title)}</h1>"
           f"<p>{'The book was removed from the server. Refresh the catalog '
                '— it no longer appears under All novels.' if ok else
                'No such file in the library. It may have been deleted already.'}</p>")
    return _epub_from_html(msg, title)


def _epub_from_html(body_html: str, title: str) -> bytes:
    """Build a tiny valid EPUB wrapping arbitrary HTML (confirmation pages)."""
    ident = uuid.uuid4().hex
    container = """<?xml version="1.0"?>
<container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
  <rootfiles><rootfile full-path="OEBPS/content.opf" media-type="application/oebps-package+xml"/></rootfiles>
</container>"""
    opf = f"""<?xml version="1.0" encoding="utf-8"?>
<package xmlns="http://www.idpf.org/2007/opf" version="2.0" unique-identifier="id">
  <metadata xmlns:dc="http://purl.org/dc/elements/1.1/">
    <dc:title>{escape(title)}</dc:title>
    <dc:creator>novel-bridge</dc:creator>
    <dc:language>en</dc:language>
    <dc:identifier id="id">urn:uuid:{ident}</dc:identifier>
  </metadata>
  <manifest>
    <item id="ncx" href="toc.ncx" media-type="application/x-dtbncx+xml"/>
    <item id="c1" href="c1.xhtml" media-type="application/xhtml+xml"/>
  </manifest>
  <spine toc="ncx"><itemref idref="c1"/></spine>
</package>"""
    ncx = """<?xml version="1.0" encoding="utf-8"?>
<ncx xmlns="http://www.daisy.org/z3986/2005/ncx/" version="2005-1">
  <head/><docTemplate><navMap><navPoint id="n1" playOrder="1"><navLabel><text>Info</text></navLabel><content src="c1.xhtml"/></navPoint></navMap></docTemplate>
</ncx>"""
    page = f"""<?xml version="1.0" encoding="utf-8"?>
<html xmlns="http://www.w3.org/1999/xhtml"><head><title>{escape(title)}</title></head>
<body>{body_html}</body></html>"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", container)
        z.writestr("OEBPS/content.opf", opf)
        z.writestr("OEBPS/toc.ncx", ncx)
        z.writestr("OEBPS/c1.xhtml", page)
    return buf.getvalue()


@app.get("/opds/manage", response_class=Response)
def opds_manage_route(request: Request):
    b = base_url(request)
    entries = []
    for book in library_books():
        href = f"{b}/opds/delete?name={quote(book['name'])}"
        author = (f"\n    <author><name>{escape(book['author'])}</name></author>"
                  if book.get("author") else "")
        entries.append(f"""  <entry>
    <id>urn:nbr:del:{escape(book['name'])}</id>
    <title>{escape(book['title'])}</title>{author}
    <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime(book['mtime']))}</updated>
    <content type="text">Tap to DELETE this book from the server</content>
    <link rel="http://opds-spec.org/acquisition" href="{href}" type="application/epub+zip"/>
  </entry>""")
    if not entries:
        entries.append("""  <entry>
    <id>urn:nbr:del:empty</id>
    <title>Library is empty</title>
    <updated>""" + time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime()) + """</updated>
    <content type="text">No books to delete.</content>
  </entry>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <id>urn:nbr:manage</id>
  <title>Delete books — tap one to remove it</title>
  <updated>{time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())}</updated>
  <link rel="self" href="{b}/opds/manage" type="{OPDS_TYPE}"/>
{chr(10).join(entries)}
</feed>"""
    return Response(feed, media_type=OPDS_TYPE)


@app.get("/opds/delete", response_class=Response)
def opds_delete_route(request: Request, name: str = ""):
    ok = delete_book(name)
    title = unquote(name)
    return Response(deleted_placeholder_epub(title, ok),
                    media_type="application/epub+zip",
                    headers={"Content-Disposition":
                             'attachment; filename="deleted.epub"'})


@app.post("/api/delete")
async def api_delete(request: Request):
    body = await request.json()
    name = (body.get("name") or "").strip()
    if not name:
        return {"error": "missing name"}
    return {"deleted": delete_book(name)}


# ------------------------------------------------------------------- files & API

@app.get("/epub/{name}")
def get_epub(name: str):
    requested = sanitize(unquote(name))
    path = LIBRARY / requested
    if not path.is_file() or path.suffix != ".epub":
        path = next((p for p in LIBRARY.glob("*.epub")
                     if sanitize(p.name) == requested), None)
    if not path:
        return Response("not found", status_code=404)
    return Response(path.read_bytes(), media_type="application/epub+zip",
                    headers={"Content-Disposition":
                             f'attachment; filename="{quote(path.name)}"'})


@app.post("/api/add")
async def api_add(request: Request):
    body = await request.json()
    url = (body.get("url") or "").strip()
    if not urlparse(url).scheme.startswith("http"):
        return {"error": "invalid url"}
    job = add_job(url, title=body.get("title") or url)
    return job


JOB_CONTROLS = {
    "queued": [],
    "running": ["pause"],
    "paused": ["resume", "delete"],
    "interrupted": ["restart", "delete"],
    "done": ["delete"],
    "failed": ["restart", "delete"],
}


def job_progress(job_id: str) -> dict:
    novels_dir = WORK / job_id / ".lncrawl" / "novels"
    done = 0
    if novels_dir.is_dir():
        done = sum(1 for chapters in novels_dir.glob("*/chapters")
                   for _ in chapters.glob("*.zst"))
    return {"chapters_done": done, "chapters_total": None}


@app.get("/api/jobs")
def api_jobs():
    jobs = []
    for job in reversed(load_jobs()["jobs"][-50:]):
        jobs.append(dict(job, progress=job_progress(job["id"]),
                         controls=JOB_CONTROLS.get(job["status"], [])))
    return {"jobs": jobs}


def rebirth_failed_job(job_id: str) -> dict:
    """Single validated path (besides update_job) allowed to change a job's status:
    rebirths a failed/interrupted job as a queued entry under the same id, work dir
    and resume accounting; failed stays terminal in JOB_TRANSITIONS."""
    job = get_job(job_id)
    if job is None:
        return {"ok": False, "code": 404, "error": "unknown job"}
    if job["status"] not in ("failed", "interrupted"):
        return {"ok": False, "code": 409,
                "error": "only failed or interrupted jobs can be restarted "
                         f"(status: {job['status']})"}
    cap = MAX_RESUME_ATTEMPTS
    count = job.get("resume_count") or 0
    if count >= cap:
        return {"ok": False, "code": 409,
                "error": f"resume cap reached ({count}/{cap}) — delete the job or "
                         "raise NBR_MAX_RESUME_ATTEMPTS"}
    note = (f"\n[restarted by user — re-queued with --resume in the same work "
            f"dir (attempt {count + 1}/{cap})]")
    if job["status"] == "interrupted":
        update_job(job_id, status="queued", resume_count=count + 1,
                   log=(job.get("log") or "") + note)
    else:
        fresh = {
            **{k: v for k, v in job.items()
               if k not in ("status", "finished", "fail_reason", "file")},
            "status": "queued",
            "finished": None,
            "resume_count": count + 1,
            "log": (job.get("log") or "") + note,
        }

        def _replace(data):
            data["jobs"] = [fresh if j["id"] == job_id else j
                            for j in data["jobs"]]

        mutate_jobs(_replace)
    return {"ok": True, "status": "queued"}


@app.post("/api/jobs/{job_id}/pause")
def api_job_pause(job_id: str):
    job = get_job(job_id)
    if job is None:
        return JSONResponse({"error": "unknown job"}, status_code=404)
    if job["status"] != "running":
        return JSONResponse(
            {"error": f"only running jobs can be paused (status: {job['status']})"},
            status_code=409)
    update_job(job_id, status="paused",
               log=(job.get("log") or "") +
                   "\n[paused by user — crawler stopped; chapter cache kept]")
    terminated = terminate_crawler(job_id)
    return {"ok": True, "status": "paused", "crawler_terminated": terminated}


@app.post("/api/jobs/{job_id}/resume")
def api_job_resume(job_id: str):
    job = get_job(job_id)
    if job is None:
        return JSONResponse({"error": "unknown job"}, status_code=404)
    if job["status"] != "paused":
        return JSONResponse(
            {"error": f"only paused jobs can be resumed (status: {job['status']})"},
            status_code=409)
    cap = MAX_RESUME_ATTEMPTS
    count = job.get("resume_count") or 0
    if count >= cap:
        return JSONResponse(
            {"error": f"resume cap reached ({count}/{cap}) — delete the job or "
                      "raise NBR_MAX_RESUME_ATTEMPTS"},
            status_code=409)
    count += 1
    updated = update_job(job_id, status="running", resume_count=count,
                         log=(job.get("log") or "") +
                             f"\n[resumed by user — crawler re-run with --resume "
                             f"(attempt {count}/{MAX_RESUME_ATTEMPTS})]")
    if updated is None:
        return JSONResponse({"error": "unknown job"}, status_code=404)
    Thread(target=run_job, args=(job_id,), kwargs={"resume": True},
           daemon=True).start()
    return {"ok": True, "status": "running"}


@app.post("/api/jobs/{job_id}/restart")
def api_job_restart(job_id: str):
    result = rebirth_failed_job(job_id)
    if not result["ok"]:
        return JSONResponse({"error": result["error"]}, status_code=result["code"])
    Thread(target=run_job, args=(job_id,), kwargs={"resume": True},
           daemon=True).start()
    return {"ok": True, "status": "queued"}


@app.post("/api/jobs/{job_id}/delete")
def api_job_delete(job_id: str):
    with JOBS_LOCK:
        job = get_job(job_id)
        if job is None:
            return JSONResponse({"error": "unknown job"}, status_code=404)
        if job["status"] not in ("paused", "done", "failed", "interrupted"):
            return JSONResponse(
                {"error": "only paused, finished, failed or interrupted jobs can be "
                          f"deleted (status: {job['status']}) — stop the job first"},
                status_code=409)
        if job["status"] == "paused":
            terminate_crawler(job_id)

        def _remove(data):
            data["jobs"] = [j for j in data["jobs"] if j["id"] != job_id]

        mutate_jobs(_remove)
    shutil.rmtree(WORK / job_id, ignore_errors=True)
    return {"ok": True, "deleted": job_id}


@app.get("/api/library")
def api_library():
    return {"books": library_books()}


def _metadata_field(body: dict, key: str) -> str | None:
    if key not in body or body[key] is None:
        return None
    value = body[key]
    if not isinstance(value, str):
        raise ValueError(f"{key} must be a string")
    value = re.sub(r"[\x00-\x1f\x7f-\x9f]+", "", value).strip()
    if not value:
        raise ValueError(f"{key} must not be empty")
    if len(value) > 200:
        raise ValueError(f"{key} must be at most 200 characters")
    return value


@app.post("/api/library/{name}/edit")
async def api_library_edit(name: str, request: Request):
    requested = sanitize(unquote(name))
    path = LIBRARY / requested
    if not path.is_file() or path.suffix != ".epub":
        path = next((p for p in LIBRARY.glob("*.epub")
                     if sanitize(p.name) == requested), None)
    if not path:
        return JSONResponse({"error": "not found"}, status_code=404)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse({"error": "invalid JSON body"}, status_code=400)
    if not isinstance(body, dict):
        return JSONResponse({"error": "expected a JSON object body"},
                            status_code=400)
    try:
        title = _metadata_field(body, "title")
        author = _metadata_field(body, "author")
    except ValueError as exc:
        return JSONResponse({"error": str(exc)}, status_code=400)
    if title is None and author is None:
        return JSONResponse(
            {"error": "provide at least one of 'title' or 'author'"},
            status_code=400)
    key = sanitize(path.name)

    def _apply(data):
        entry = data.get(key)
        entry = dict(entry) if isinstance(entry, dict) else {}
        if title is not None:
            entry["title"] = title
        if author is not None:
            entry["author"] = author
        data[key] = entry

    mutate_metadata(_apply)
    book = next((b for b in library_books() if b["name"] == path.name), None)
    if book is None:
        return JSONResponse({"error": "not found"}, status_code=404)
    return {"ok": True, "book": book}


@app.get("/api/search")
def api_search(q: str, src: str = ""):
    return {"results": search_sources(q, src=src)}


@app.get("/api/sources")
def api_sources():
    health = source_health()
    return {"sources": [dict(s, unhealthy=health.get(s["id"], False))
                         for s in SOURCES]}


@app.get("/api/settings")
def api_settings_get():
    return load_settings()


@app.post("/api/settings")
async def api_settings_post(request: Request):
    body = await request.json()
    incoming = body.get("flaresolverr") if isinstance(body, dict) else None
    if not isinstance(incoming, dict):
        return JSONResponse({"error": "expected a {\"flaresolverr\": {...}} body"},
                            status_code=400)
    stored = _read_stored_settings()
    merged = {k: stored.get(k, v) for k, v in FLARESOLVERR_DEFAULTS.items()}
    if "enabled" in incoming:
        if not isinstance(incoming["enabled"], bool):
            return JSONResponse(
                {"error": "flaresolverr.enabled must be a boolean"},
                status_code=400)
        merged["enabled"] = incoming["enabled"]
    if "host" in incoming:
        if not isinstance(incoming["host"], str):
            return JSONResponse(
                {"error": "flaresolverr.host must be a string"}, status_code=400)
        host = re.sub(r"^https?://", "", incoming["host"].strip()).rstrip("/")
        if not host:
            return JSONResponse(
                {"error": "flaresolverr.host must not be empty"}, status_code=400)
        merged["host"] = host
    if "port" in incoming:
        port = incoming["port"]
        if isinstance(port, bool) or not isinstance(port, int):
            return JSONResponse(
                {"error": "flaresolverr.port must be an integer"}, status_code=400)
        if not 1 <= port <= 65535:
            return JSONResponse(
                {"error": "flaresolverr.port must be between 1 and 65535"},
                status_code=400)
        merged["port"] = port
    merged = {**merged, "status": stored.get("status") or "unknown"}
    save_settings(merged)
    return load_settings()


@app.post("/api/settings/flaresolverr/test")
def api_flaresolverr_test():
    fs = load_settings()["flaresolverr"]
    status = flaresolverr_test(fs)
    stored = _read_stored_settings()
    for key in ("enabled", "host", "port"):
        stored[key] = fs[key]
    stored = {**stored, "status": status}
    save_settings(stored)
    return load_settings()


# ------------------------------------------------------------------- web UI

UI_DIR = Path(__file__).resolve().parent / "ui"

app.mount("/ui", StaticFiles(directory=UI_DIR, check_dir=False), name="ui")


@app.get("/")
def index():
    return FileResponse(UI_DIR / "index.html", media_type="text/html")
