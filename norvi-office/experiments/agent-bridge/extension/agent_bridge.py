"""Norvi Office Agent Bridge: UNO entry points (startup job and dev.norvi.agent: commands)."""
import unohelper
from com.sun.star.frame import XDispatch, XDispatchProvider
from com.sun.star.lang import XInitialization
from com.sun.star.task import XJob

from norvi_agent import runtime

PROTOCOL = "dev.norvi.agent:"


class StartJob(unohelper.Base, XJob):
    def __init__(self, ctx):
        self.ctx = ctx

    def execute(self, _arguments):
        runtime.start(self.ctx)
        return None


class Handler(unohelper.Base, XInitialization, XDispatchProvider, XDispatch):
    def __init__(self, ctx):
        self.ctx = ctx
        self.frame = None

    def initialize(self, arguments):
        if arguments:
            self.frame = arguments[0]
        runtime.start(self.ctx)

    def queryDispatch(self, url, _target, _flags):
        return self if url.Complete.startswith(PROTOCOL) else None

    def queryDispatches(self, requests):
        return tuple(self.queryDispatch(r.FeatureURL, r.FrameName, r.SearchFlags) for r in requests)

    def dispatch(self, url, _arguments):
        runtime.command(self.ctx, self.frame, url.Complete)

    def addStatusListener(self, _listener, _url):
        pass

    def removeStatusListener(self, _listener, _url):
        pass


g_ImplementationHelper = unohelper.ImplementationHelper()
g_ImplementationHelper.addImplementation(StartJob, "dev.norvi.office.AgentBridgeJob", ("com.sun.star.task.Job",))
g_ImplementationHelper.addImplementation(Handler, "dev.norvi.office.AgentBridgeHandler",
                                         ("com.sun.star.frame.ProtocolHandler",))
