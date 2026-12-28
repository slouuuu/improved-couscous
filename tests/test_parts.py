import sys,asyncio,time; sys.path.insert(0,str(__import__('pathlib').Path(__file__).parent.parent))
import pytest
from lyrics import *; from sources import *; import server
from aiohttp import web
def test_lrc():
    r=parse_lrc("[ar:x]\n[00:12.50]Hi there\n[00:10.00][01:00.00]Twice\n[00:20.00]\n[00:30.0]<00:30.00>Glow <00:30.80>up")
    assert [l['t'] for l in r]==[10,12.5,20,30,60]; assert r[3]['words']==[{'t':30,'text':'Glow '},{'t':30.8,'text':'up'}]; assert r[3]['text']=='Glow up'
@pytest.mark.parametrize('a,b',[(("Foo - Bar (Official Video)","FooVEVO"),("Bar","Foo")),(("Song - Remastered 2011","Queen"),("Song - Remastered 2011","Queen")),(("Bar","Foo - Topic"),("Bar","Foo")),(("Foo - Bar",""),("Bar","Foo")),(("Song (Live at X)","Y"),("Song (Live at X)","Y"))])
def test_tidy(a,b): assert tidy(*a)==b
def test_pick():
    assert pick([{'syncedLyrics':'a','duration':200},{'syncedLyrics':'b','duration':183}],181)['syncedLyrics']=='b'
    assert pick([{'syncedLyrics':'a','duration':200}],181) is None
def test_shazam():
    t=EarSource.parse({'matches':[{'offset':42.5}],'track':{'title':'T','subtitle':'A','images':{'coverarthq':'u'},'sections':[{'metadata':[{'title':'Album','text':'Al'}]}]}},time.monotonic()-10)
    assert 52.4<t.now()<52.7 and t.album=='Al'; assert EarSource.parse({'matches':[]},0) is None
def test_flow():
    async def go():
        api=web.Application(); seen=[]
        async def get(r): seen.append(dict(r.query)); return web.Response(status=404)
        async def search(r): return web.json_response([{'syncedLyrics':'[00:01.00]hey','duration':101}])
        async def art(r): return web.Response(body=b'\xff\xd8xx',content_type='image/jpeg')
        api.router.add_get('/get',get);api.router.add_get('/search',search);api.router.add_get('/c',art)
        run=web.AppRunner(api);await run.setup();await web.TCPSite(run,'127.0.0.1',9911).start()
        s=server.Server({**server.DEFAULTS},False)
        class Src: current=None
        a,b=Src(),Src(); s.sources=[a,b]; sent=[]
        async def send(m): sent.append(dict(m))
        s.send=send
        async with aiohttp.ClientSession() as s.http:
            s.lookup=Lookup(s.http); s.lookup.API='http://127.0.0.1:9911'
            w=asyncio.create_task(s.watch())
            a.current=Track('pc','S','A',duration=100,position=5,art_url='http://127.0.0.1:9911/c')
            await asyncio.sleep(1.2)
            assert sent[0]['type']=='track' and s.message['lines'][0]['text']=='hey' and s.message['art'].startswith('/art/')
            assert seen[0]['duration']=='100'
            a.current.playing=False; b.current=Track('speakers','S2','B',art_url='http://127.0.0.1:9911/c'); await asyncio.sleep(1)
            assert s.message['title']=='S2'
            a.current=b.current=None; await asyncio.sleep(.8); assert s.message=={'type':'idle'}
            w.cancel()
        await run.cleanup()
    import aiohttp; asyncio.run(go())
def test_lyricsfile():
    y='''metadata: {instrumental: false}
lines:
  - text: Hello world
    start_ms: 1000
    words:
      - text: "Hello "
        start_ms: 1000
      - text: world
        start_ms: 1500
  - text: Plain line here
    start_ms: 4000
  - text: Next
    start_ms: 6000
'''
    l=finish(read_hit({'hasWordSync':True,'lyricsfile':y,'syncedLyrics':'[00:01.00]no'}),True)
    assert l[0]['text']=='Hello world' and l[0]['words'][0]=={'t':1.0,'text':'Hello ','end':1.5} and l[0]['words'][1]['end']==3.0
    assert l[1]['guess'] and ''.join(w['text'] for w in l[1]['words'])=='Plain line here' and l[1]['words'][-1]['end']<=6
    assert read_hit({'hasWordSync':True,'lyricsfile':'a: [b','syncedLyrics':'[00:01.00]ok'})==[{'t':1.0,'text':'ok'}]
    assert 'words' not in finish(parse_lrc('[00:01.00]x y'),False)[0]
    assert len(finish(parse_lrc('[00:01.00]君の名は'),True)[0]['words'])==4
    a={'syncedLyrics':'a','duration':181}; b={'syncedLyrics':'b','duration':182,'hasWordSync':True}
    assert pick([a,b],181) is b

def fake(now, code=3):
    d0=now-now%86400-86400
    H=[d0+3600*i for i in range(144)]
    import math
    t=[1.5+3.5*math.sin((h-d0)/86400*2*math.pi-2.2) for h in H]
    c=[71 if 20<=(i%24)<24 else 3 if i%24<9 else 2 for i in range(144)]
    return {"current":{"temperature_2m":2.4,"apparent_temperature":-1.2,"weather_code":code,"is_day":1},"hourly":{"time":H,"temperature_2m":t,"weather_code":c,"precipitation_probability":[70 if x==71 else 5 for x in c]},
     "daily":{"weather_code":[3,71,2,61,0,3],"temperature_2m_max":[4,3,5,6,2,1],"temperature_2m_min":[-1,-2,0,1,-4,-5],"sunrise":[d0+86400*i+6.75*3600 for i in range(6)],"sunset":[d0+86400*i+15.1*3600 for i in range(6)]}}
def test_weather():
    from weather import Weather, home_zone
    import os
    async def go():
        seen=[]
        async def geo(r): seen.append(dict(r.query)); return web.json_response({"results":[{"name":"Vienna","timezone":"America/New_York","latitude":1,"longitude":2},{"name":"Vienna","timezone":"Europe/Vienna","latitude":48.2,"longitude":16.4,"country":"Austria"}]})
        now=time.time()
        w=Weather(None,""); 
        async def j(url,params):
            seen.append(params)
            return {"results":[{"name":"Vienna","timezone":"America/New_York"},{"name":"Vienna","timezone":"Europe/Vienna","latitude":48.2,"longitude":16.4}]} if "geocoding" in url else fake(now)
        w._json=j; os.environ["TZ"]="Europe/Vienna"
        r=await w.fetch()
        assert seen[0]["name"]=="Vienna" and seen[1]["latitude"]=="48.2" and len(r["hours"]) in (29,30)
        os.environ["TZ"]="UTC"; assert home_zone()==""; w2=Weather(None,""); w2._json=j; assert await w2.fetch() is None
        del os.environ["TZ"]
    asyncio.run(go())
def test_screen():
    from screen import Screen
    busy, front = [False], [True]
    s=Screen(10,lambda:busy[0],lambda:front[0]); t=s.last
    assert s.step(t+599)=="" and s.step(t+601)=="off" and s.step(t+700)==""
    busy[0]=True; assert s.step(t+800)=="on"
    busy[0]=False; front[0]=False; assert s.step(t+9000)==""   # someone uses the screen for something else
