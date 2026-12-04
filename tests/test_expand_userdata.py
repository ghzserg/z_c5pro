import importlib.util, tempfile, struct, uuid, unittest
from pathlib import Path
spec = importlib.util.spec_from_file_location('expand', Path(__file__).resolve().parents[1] / '.shell' / 'zmod_expand_userdata.py')
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)

class GPTTests(unittest.TestCase):
    def fixture(self, count=8, valid_backup=False):
        f=tempfile.TemporaryFile(); self.addCleanup(f.close)
        sectors=100000; f.truncate(sectors*512)
        e=bytearray(count*128)
        for i,name in enumerate(m.NAMES):
            offset=i*128; e[offset:offset+16]=uuid.uuid4().bytes_le; e[offset+16:offset+32]=uuid.uuid4().bytes_le
            struct.pack_into('<QQQ',e,offset+32,2048+i*1000,3047+i*1000, i)
            b=name.encode('utf-16le'); e[offset+56:offset+56+len(b)]=b
        h=bytearray(512); h[:8]=b'EFI PART'; struct.pack_into('<II',h,8,0x10000,92)
        struct.pack_into('<Q',h,40,34); h[56:72]=uuid.uuid4().bytes_le
        struct.pack_into('<II',h,80,count,128)
        oldalt=20000; last=oldalt-33 if valid_backup else oldalt
        h=m.new_header(h,1,oldalt,last,2,e,count)
        mbr=bytearray(512); mbr[450]=0xee; struct.pack_into('<II',mbr,454,1,oldalt); mbr[510:]=b'\x55\xaa'
        m.write_at(f,0,mbr); m.write_at(f,1,h); m.write_at(f,2,e)
        if valid_backup:
            m.write_at(f,oldalt-32,e); m.write_at(f,oldalt,m.new_header(h,oldalt,1,last,oldalt-32,e,count))
        f.flush(); return f,sectors,bytes(e),h
    def test_growth(self):
        for count in (8,128):
            for valid in (False,True):
                with self.subTest(count=count, valid=valid):
                    f,n,e,h=self.fixture(count,valid); p=m.plan(f,n)
                    self.assertTrue(p['changed']); self.assertEqual(p['new_last'],n-34)
                    m.check_zero(f,p['end']+1,p['new_table'],p['old_backup'])
                    with tempfile.TemporaryDirectory() as d:
                        m.backup(f,p,d,n); self.assertEqual(len(list(Path(d).iterdir())),1)
                    m.apply(f,p); q=m.plan(f,n); self.assertFalse(q['changed'])
                    ph,pe,_=m.header(f,1,n); bh,be,_=m.header(f,n-1,n)
                    self.assertEqual(pe,be); self.assertEqual(ph[56:72],h[56:72]); self.assertEqual(pe[:6*128+40],e[:6*128+40]); self.assertEqual(pe[6*128+48:],e[6*128+48:]); self.assertEqual(struct.unpack_from('<Q',pe,6*128+40)[0],n-34)
    def test_bad_crc(self):
        f,n,_,_=self.fixture(); m.write_at(f,2,b'\0'); f.flush()
        with self.assertRaises(RuntimeError): m.plan(f,n)
    def test_unknown_tail(self):
        f,n,_,_=self.fixture(); p=m.plan(f,n); m.write_at(f,p['end']+1,b'X'); f.flush()
        with self.assertRaises(RuntimeError): m.check_zero(f,p['end']+1,p['last']+1)
    def test_conflicting_backup(self):
        f,n,e,h=self.fixture(); m.write_at(f,n-33,e); m.write_at(f,n-1,m.new_header(h,n-1,1,n-34,n-33,e,8)); f.flush()
        with self.assertRaises(RuntimeError): m.plan(f,n)
    def test_hybrid_mbr(self):
        f,n,_,_=self.fixture(); x=bytearray(m.read_at(f,0,512)); x[466]=0x83; m.write_at(f,0,x); f.flush()
        with self.assertRaises(RuntimeError): m.plan(f,n)

if __name__=='__main__': unittest.main()
