import json,subprocess,time,urllib.request as u,re,os,sys
def get(x): return json.load(u.urlopen(u.Request(x,headers={"User-Agent":"x"})))
S=["So in college, I was a government major, which means I had to write a lot of papers.","Now, when a normal student writes a paper, they might spread the work out a little like this.","So, you know, you get started maybe a little slowly, but you get enough done in the first week that, with some heavier days later on, everything gets done and things stay civil.","But then came my 90-page senior thesis, a paper you're supposed to spend a year on.","Dude, you totally blew it. She's never gonna forgive you for that.","お前、本当にそれでいいのか？後悔しても知らないぞ。","昨日の試合、最後の最後で逆転されちゃったんだよね。","왜 이제 왔어? 얼마나 걱정했는지 알아?"]
M=[("unsloth/Hy-MT2-1.8B-GGUF","UD-IQ2_M"),("unsloth/Hy-MT2-1.8B-GGUF","UD-IQ3_XXS"),("unsloth/Hy-MT2-1.8B-GGUF","Q3_K_S")]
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

f="Hy-MT2-1.8B-Q4_K_M.gguf";subprocess.check_call(["curl","-fsSL","-o","m.gguf","https://huggingface.co/tencent/Hy-MT2-1.8B-GGUF/resolve/main/"+f])
p=subprocess.Popen([exe,"-m","m.gguf","--port","8099","--jinja","-c","2048","-np","1","-t","4"],stdout=open("log","w"),stderr=subprocess.STDOUT)
for _ in range(100):
    try: u.urlopen("http://127.0.0.1:8099/health"); break
    except Exception: time.sleep(.5)
C=[("I was a government major, which means I had to write a lot of papers. Now, when a normal student writes a paper, they might spread the work out a little like this.","I would have it all ready to go, but then actually the paper would come along and then I would kind of do this."),
("I would have it all ready to go, but then actually the paper would come along and then I would kind of do this.","And that would happen to every single paper."),
("But then came my 90-page senior thesis.","of paper you're supposed to spend a year on."),("昨日の試合どうだった？","最後の最後で逆転されちゃったんだよね。")]
for name,T in [("none","将以下文本翻译为繁体中文，注意只需要输出翻译后的结果，不要额外解释：\n\n{s}"),
 ("ctx","{c}\n参考上面的信息，把下面的文本翻译成繁体中文，注意不需要翻译上文，也不要额外解释：\n{s}"),
 ("ctx2","以下是影片字幕的前文，仅供参考，不要翻译：\n{c}\n\n将以下文本翻译为繁体中文，注意只需要输出翻译后的结果，不要额外解释：\n\n{s}")]:
    print("## CTX",name)
    for c,s in C:
        t=time.time();r=u.Request("http://127.0.0.1:8099/v1/chat/completions",json.dumps({"messages":[{"role":"user","content":T.replace("{c}",c).replace("{s}",s)}],"temperature":0,"max_tokens":150}).encode(),{"Content-Type":"application/json"})
        print("  ",json.load(u.urlopen(r,timeout=90))["choices"][0]["message"]["content"].strip().replace("\n"," / "),round(time.time()-t,2))
p.kill()
import faster_whisper,faster_whisper.transcribe as tr;from faster_whisper.audio import pad_or_trim as pot,decode_audio
m=faster_whisper.WhisperModel("small",device="cpu",compute_type="int8",cpu_threads=4)
B="https://huggingface.co/datasets/Xenova/transformers.js-docs/resolve/main/"
A=[]
for f,cs in [("ted_60.wav",[(3.3,7.1),(7.3,10.8),(14.7,20),(28.6,33.8),(39.5,43.4),(45.8,50.6)]),("japanese-audio.wav",[(.3,6.4)]),("french-audio.wav",[(3.3,6.3)]),("jfk.wav",[(5.3,10.7)])]:
    subprocess.check_call(["curl","-fsSL","-o",f,B+f]);a=decode_audio(f)
    A+=[a[int(x*16000):int(y*16000)] for x,y in cs]
for L in (3000,1500,1000,800):
    tr.pad_or_trim=lambda x,length=3000,axis=-1,L=L:pot(x,L,axis=axis)
    t=time.time();o=[]
    for a in A:
        s,i=m.transcribe(a,beam_size=1,condition_on_previous_text=False,without_timestamps=True,temperature=[0.0,.4]);o.append(i.language+f"{i.language_probability:.2f} "+" ".join(z.text for z in s))
    print("## PAD",L,round((time.time()-t)/len(A),2),"s/seg");print("   "+"\n   ".join(o))
