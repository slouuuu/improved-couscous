import sys; sys.path.insert(0,str(__import__('pathlib').Path(__file__).parent.parent))
import pytest
from datetime import datetime
from commands import *
N=datetime(2026,12,27,21,30)
@pytest.mark.parametrize("t,want,args",[
("Set a timer for ten minutes.","set_timer",dict(seconds=600,name="")),("Set a timer for 10 minutes","set_timer",dict(seconds=600)),
("Set a pasta timer for 8 and a half minutes.","set_timer",dict(seconds=510,name="pasta")),("Set a timer for an hour and a half","set_timer",dict(seconds=5400)),
("set a 5 minute timer","set_timer",dict(seconds=300,name="")),("Set a twenty-five minute timer called eggs","set_timer",dict(seconds=1500,name="eggs")),
("timer for half an hour","set_timer",dict(seconds=1800)),("set a timer for 2 minutes 30","set_timer",dict(seconds=150)),("set a timer for 1 hour and 20 minutes","set_timer",dict(seconds=4800)),
("set a timer for 90 seconds please","set_timer",dict(seconds=90)),("Remind me in 10 minutes to call mom","set_timer",dict(seconds=600,name="call mom")),("Remind me to call mom in 10 minutes","set_timer",dict(seconds=600,name="call mom")),
("set a timer","ask",{}),("How much time is left on the timer?","timer_left",{}),("Cancel the timer.","cancel_timer",dict(name="")),("cancel the pasta timer","cancel_timer",dict(name="pasta")),("cancel all timers","cancel_timer",dict(name="")),
("Wake me up at half past seven.","set_alarm",dict(at=datetime(2026,12,28,7,30))),("Set an alarm for 7","set_alarm",dict(at=datetime(2026,12,28,7,0))),("set an alarm for 6:45 tomorrow","set_alarm",dict(at=datetime(2026,12,28,6,45))),
("set an alarm for 10 pm","set_alarm",dict(at=datetime(2026,12,27,22,0))),("wake me at quarter to eight","set_alarm",dict(at=datetime(2026,12,28,7,45))),("set an alarm for 7:15 a.m.","set_alarm",dict(at=datetime(2026,12,28,7,15))),
("wake me up in twenty minutes","set_alarm",dict(at=datetime(2026,12,27,21,50))),("set an alarm for 22 45","set_alarm",dict(at=datetime(2026,12,27,22,45))),("when is my alarm","alarm_when",{}),("Cancel the alarm.","cancel_alarm",{}),("turn off my alarm","cancel_alarm",{}),
("Play some Daft Punk.","play",dict(kind="some",name="daft punk")),("Place some daft punk","play",dict(kind="some",name="daft punk")),("Play Bohemian Rhapsody by Queen.","play",dict(kind="song",name="bohemian rhapsody",artist="queen")),
("Play the album Random Access Memories.","play",dict(kind="album",name="random access memories")),("Play something by Falco.","play",dict(kind="artist",name="falco")),("play some jazz music","play",dict(kind="some",name="jazz")),
("play my chill playlist","play",dict(kind="playlist")),("Play Rain by the Beatles","play",dict(kind="song",name="rain",artist="the beatles")),("play stop by the spice girls","play",dict(name="stop")),("Can you play Nirvana on Spotify","play",dict(kind="any",name="nirvana")),
("play a song by Falco","play",dict(kind="artist",name="falco")),("play the song Hurt by Johnny Cash","play",dict(kind="song",name="hurt",artist="johnny cash")),("play stand by me by ben e king","play",dict(name="stand by me",artist="ben e king")),
("add Take On Me to the queue","queue",dict(name="take on me")),("Skip this song.","next",{}),("Kip the song.","next",{}),("Hit the song.","next",{}),("next","next",{}),("Next song please","next",{}),("go back","prev",{}),("play that again","restart",{}),
("Pause.","pause",{}),("stop","pause",{}),("Stop the music","pause",{}),("play","resume",{}),("resume","resume",{}),("play music","resume",{}),("shuffle","shuffle",dict(on=True)),("turn off shuffle","shuffle",dict(on=False)),
("Turn the volume down to 30%.","volume",dict(to=30)),("turn it up","volume",dict(by=10)),("louder","volume",dict(by=10)),("a bit quieter","volume",dict(by=-10)),("volume fifty","volume",dict(to=50)),("mute","volume",dict(mute=True)),("turn the volume down by 20","volume",dict(by=-20)),
("What's the weather like tomorrow?","weather",dict(day="tomorrow",wet=False)),("Will it rain tonight?","weather",dict(day="tonight",wet=True)),("do i need an umbrella","weather",dict(wet=True)),("What time is it?","time",{}),("what's the date","date",{}),
("What song is this?","whats_playing",{}),("What's playing?","whats_playing",{}),("who sings this","whats_playing",{}),("never mind","nothing",{}),("what can you do","help",{}),("snooze","snooze",{}),("the harvest was late this year","unknown",{}),("",'nothing',{}),("I never knew. Play some daft punk.","play",dict(name="daft punk")),("Rain on the glass. The walls are blue.","unknown",{})])
def test_cmd(t,want,args):
    k,a=understand(t,N); assert k==want,(k,a)
    for x,y in args.items(): assert a.get(x)==y,(x,a)
