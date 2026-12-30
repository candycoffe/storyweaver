import os, socket, ipaddress
if os.environ.get("SW_TEST_NETWORK_GUARD")=="1":
    def local(host):
        if host in ("localhost","",None):return True
        try:return ipaddress.ip_address(host).is_loopback
        except (ValueError,TypeError):return False
    def safeaddr(address):return not isinstance(address,tuple) or local(address[0])
    for name in ("connect","connect_ex"):
        original=getattr(socket.socket,name)
        def wrapped(self,address,_original=original):
            if not safeaddr(address):raise OSError("isolated test prohibits external network")
            return _original(self,address)
        setattr(socket.socket,name,wrapped)
    orig=socket.getaddrinfo
    def gai(host,*args,**kw):
        if not local(host):raise OSError("isolated test prohibits external DNS")
        return orig(host,*args,**kw)
    socket.getaddrinfo=gai

