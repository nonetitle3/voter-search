# ভোটার তালিকা সার্চ (সংস্করণ ৪ — পাসওয়ার্ডসহ)

## আপডেট
1. রিপোজিটরিতে **Add file ▸ Upload files** → জিপের সব ফাইল টেনে দিন → **Commit changes**।
2. Codespace Terminal-এ `git pull`, তারপর `pkill -f server.py`।

## অন্যদের সঙ্গে শেয়ার (পাসওয়ার্ডসহ)
দুটো আলাদা পাসওয়ার্ড (প্রতিটি কমপক্ষে ৮ অক্ষর):
- `VOTER_ADMIN_PASSWORD` — অ্যাডমিন: অনুসন্ধান + PDF আপলোড + মুছা + ব্যাকআপ + CSV
- `VOTER_VIEW_PASSWORD` — দর্শক: শুধু অনুসন্ধান (আপলোড/ব্যাকআপ/CSV নেই)

**Codespace-এ (স্থায়ীভাবে):** github.com/settings/codespaces → **New secret** → উপরের দুই নামে দুটো secret বানান, Repository access-এ আপনার রিপোজিটরি দিন। তারপর Codespace Rebuild/Restart করুন।
**অথবা শুধু এখনকার জন্য:**
```
export VOTER_ADMIN_PASSWORD='আপনার-শক্ত-পাসওয়ার্ড'
export VOTER_VIEW_PASSWORD='দর্শকদের-পাসওয়ার্ড'
python server.py --no-browser
```
তারপর Ports ট্যাবে 8765 → রাইট-ক্লিক → **Port Visibility ▸ Public**; লিংকটা ও **দর্শক পাসওয়ার্ড** ব্যক্তিদের দিন। অ্যাডমিন পাসওয়ার্ড কাউকে দেবেন না।

নিরাপত্তা:
- লগইন ছাড়া কোনো পেজ/ডেটা খোলে না; ৫ বার ভুল পাসওয়ার্ড দিলে ১০ মিনিট লক।
- পাসওয়ার্ড ছাড়া সার্ভার শুধু নিজের কম্পিউটারেই চলে (নেটওয়ার্কে খুলতে চাইলে চালুই হয় না)।
- Codespace বন্ধ থাকলে লিংকও বন্ধ। সবসময় চালু রাখতে স্থায়ী হোস্টিং লাগবে (`HOST=0.0.0.0` ও `PORT` দিয়ে চালান)।
- পাসওয়ার্ড বদলাতে/বন্ধ করতে secret বদলে Restart করুন; পুরোনো লগইন সেশন বন্ধ হয়ে যায়।

## Render-এ চালানো (স্থায়ী লিংক)
**সুপারিশ (ডেটা স্থায়ী থাকে):** repo-তে `render.yaml` আছে।
1. render.com-এ GitHub দিয়ে সাইন-আপ → **New + ▸ Blueprint** → আপনার (Private) রিপোজিটরি বেছে নিন।
2. `VOTER_ADMIN_PASSWORD` ও `VOTER_VIEW_PASSWORD` জানতে চাইলে দুটো আলাদা পাসওয়ার্ড দিন (কমপক্ষে ৮ অক্ষর) → **Apply**। (পেইড প্ল্যান + ১ GB ডিস্ক লাগে।)
3. ডিপ্লয় শেষে `https://…onrender.com` লিংকে গিয়ে অ্যাডমিন পাসওয়ার্ডে ঢুকে **PDF আপলোড** করুন, অথবা Codespace-এর ব্যাকআপ **“ব্যাকআপ ফেরত আনুন”** দিয়ে তুলুন।

**বিনামূল্যে (ডেটা স্থায়ী নয়):** New + ▸ Web Service → Free। Build: `pip install -r requirements.txt` · Start: `python server.py --no-browser` · Environment: `HOST=0.0.0.0`, `PYTHON_VERSION=3.12.7` এবং দুই পাসওয়ার্ড। ডিস্ক নেই, তাই প্রতি রিস্টার্ট/ডিপ্লয়/ঘুম ভাঙায় ডেটা মুছে যায় — প্রতিবার ব্যাকআপ ফেরত আনতে হবে।

## পেজ
- `/` অনুসন্ধান · `/upload` PDF আপলোড ও ডেটা (শুধু অ্যাডমিন) · `/login`, `/logout`

## কমান্ড
- `python server.py` · `python import_pdfs.py` · `python import_pdfs.py --reparse`

**রিপোজিটরি Private রাখুন।**
