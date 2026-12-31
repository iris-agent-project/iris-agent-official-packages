"""The Home Assistant package's program: it checks a person's home and controls
everyday things in it, through their own Home Assistant and with their own
sign-in there.

    home.py     what a home has, what can be done with it, and one request
    look.py     Check the home
    control.py  Control everyday things
    signin.py   signing in, renewing and ending it

It keeps nothing of a home between calls: every call reads what the home has
and offers at that moment.
"""
import control
import look
import signin
from my_agent_sdk import connect, disconnect, finish, renew, serve, tool


@tool("check_the_home")
def check_the_home(words="", home=None):
    return look.check(words, home)


@tool("control_everyday_things")
def control_everyday_things(action, kind, devices=(), every_one=False, values=(), home=None):
    return control.act(action, kind, devices, every_one, values, home)


@connect
def connecting(origin):
    return signin.begin()


@finish
def finishing(state, code=None, error=None, description=None):
    signin.finish(state, code, error)


@renew
def renewing():
    signin.renew()


@disconnect
def disconnecting():
    signin.end()


serve()
