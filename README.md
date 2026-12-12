# ভোটার তালিকা সার্চ (GitHub Codespaces-এ চালানোর জন্য)

**গুরুত্বপূর্ণ:** রিপোজিটরি অবশ্যই **Private** রাখুন। `.gitignore` PDF ও ভোটার ডেটা git-এ যেতে দেয় না।

## চালানো
1. Repo-তে **Code ▸ Codespaces ▸ Create codespace on main**
2. কিছুক্ষণ পর নিজে থেকেই সার্চ পেজ খুলবে (না খুললে নিচের **PORTS** ট্যাবে 8765-এর পাশে 🌐 চাপুন)।
3. পেজের নিচের বক্সে PDF টেনে আনুন।

নিজে থেকে না চললে Codespace-এর Terminal-এ:
```
pip install -r requirements.txt
python server.py --no-browser
```
