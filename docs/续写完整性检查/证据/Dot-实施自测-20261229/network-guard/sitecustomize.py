import os
if os.environ.get("SW_TEST_NETWORK_GUARD")=="1":
    import socket, ipaddress
    def local(addr):
        if not isinstance(addr,tuple): return True
        host=addr[0]
        if host=="localhost": return True
        try:return ipaddress.ip_address(host).is_loopback
        except ValueError:return False
    for name in ("connect","connect_ex"):
        original=getattr(socket.socket,name)
        def wrapped(self,address,_original=original):
            if not local(address): raise OSError("isolated test prohibits external network")
            return _original(self,address)
        setattr(socket.socket,name,wrapped)
    orig=socket.getaddrinfo
    def gai(host,*args,**kw):
        if host is not None and not local((host,0)): raise OSError("isolated test prohibits external DNS")
        return orig(host,*args,**kw)
    socket.getaddrinfo=gai
