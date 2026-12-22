import json,subprocess,time,urllib.request as u,re,os,sys
def get(x): return json.load(u.urlopen(u.Request(x,headers={"User-Agent":"x"})))
for r in get("https://huggingface.co/api/models?search=Hy-MT2-1.8B&limit=100"):
    if 'gguf' in r['id'].lower():
        try:
            for f in get(f"https://huggingface.co/api/models/{r['id']}/tree/main"):
                if f['path'].endswith('.gguf') and f['size']<1.0e9: print(r['id'],f['path'],f['size']//10**6)
        except Exception as e: print(r['id'],e)
S=["So in college, I was a government major, which means I had to write a lot of papers.","Now, when a normal student writes a paper, they might spread the work out a little like this.","So, you know, you get started maybe a little slowly, but you get enough done in the first week that, with some heavier days later on, everything gets done and things stay civil.","But then came my 90-page senior thesis, a paper you're supposed to spend a year on.","Dude, you totally blew it. She's never gonna forgive you for that.","お前、本当にそれでいいのか？後悔しても知らないぞ。","昨日の試合、最後の最後で逆転されちゃったんだよね。","왜 이제 왔어? 얼마나 걱정했는지 알아?"]
M=[("mradermacher/Hy-MT2-1.8B-i1-GGUF","IQ3_XXS"),("mradermacher/Hy-MT2-1.8B-i1-GGUF","Q2_K"),("mradermacher/Hy-MT2-1.8B-GGUF","Q3_K_S"),("tencent/Hy-MT2-1.8B-GGUF","Q4_K_M"),("unsloth/Qwen3-0.6B-GGUF","Q4_K_M"),("unsloth/Qwen3.5-0.8B-GGUF","Q4_K_M")]
exe=sys.argv[1]
for repo,q in M:
    try:
        fs=[f for f in get(f"https://huggingface.co/api/models/{repo}/tree/main") if re.search(q+r"\.gguf$",f['path'])]
        f=fs[0]; subprocess.check_call(["curl","-fsSL","-o","m.gguf",f"https://huggingface.co/{repo}/resolve/main/{f['path']}"])
    except Exception as e: print("##",repo,q,"FAIL",e); continue
    p=subprocess.Popen([exe,"-m","m.gguf","--port","8099","--jinja","-c","2048","-np","1","-t","4","--reasoning-budget","0"],stdout=open("log","w"),stderr=subprocess.STDOUT)
    for _ in range(100):
        try: u.urlopen("http://127.0.0.1:8099/health"); break
        except Exception: time.sleep(.5)
    print("##",repo,f['path'],f['size']//10**6,"MB")
    t=time.time()
    for s in S:
        try:
            r=u.Request("http://127.0.0.1:8099/v1/chat/completions",json.dumps({"messages":[{"role":"user","content":"将以下文本翻译为繁体中文，注意只需要输出翻译后的结果，不要额外解释：\n\n"+s}],"temperature":0,"max_tokens":150,"chat_template_kwargs":{"enable_thinking":False}}).encode(),{"Content-Type":"application/json"})
            print("  ",json.load(u.urlopen(r,timeout=90))["choices"][0]["message"]["content"].strip().replace("\n"," / "))
        except Exception as e: print("  ERR",e)
    print("  time",round(time.time()-t,1)); p.kill(); p.wait()
