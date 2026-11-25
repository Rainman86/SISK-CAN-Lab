import queue
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
import tkinter as tk
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from can_gui import SiskApp

class GuiRegression(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('No graphical display')
        self.app = SiskApp(self.root)
        self.status = {'type':'status','node':0,'id':256,'bitrate':250000,'mode':'normal','state':'RUNNING','ready_mask':0,'ids':[0,0],'race_active':False}
        self.app._refresh_status(self.status)
    def tearDown(self):
        if hasattr(self,'root'):
            for token in self.root.tk.splitlist(self.root.tk.call('after', 'info')):
                self.root.after_cancel(token)
            self.root.destroy()
    def test_status_never_resets_unsaved_selection(self):
        self.app.node_var.set('2')
        self.app.bitrate_var.set('500')
        self.app.mode_var.set('LISTEN')
        self.app.race_id_var.set('123')
        with patch.object(self.root,'focus_get',side_effect=KeyError('popdown')):
            self.app._refresh_status(self.status)
        self.assertEqual([self.app.node_var.get(),self.app.bitrate_var.get(),self.app.mode_var.get(),self.app.race_id_var.get()],['2','500','LISTEN','123'])
        with patch.object(self.app,'_send') as send:
            self.app._set_node()
            send.assert_called_once_with('NODE 2')
    def test_actual_device_change_syncs(self):
        self.app._refresh_status(dict(self.status,node=2,id=512))
        self.assertEqual(self.app.node_var.get(),'2')
        self.assertEqual(self.app.race_id_var.get(),'200')
    def test_event_loop_survives_exception(self):
        self.app.events.put(self.status)
        self.app.events.put({'type':'frame','id':291,'data':'01 02','dlc':2})
        with patch.object(self.app,'_refresh_status',side_effect=KeyError('popdown')), patch.object(self.root,'after') as after:
            self.app._process_events()
            after.assert_called_once()
        self.assertEqual(len(self.app.messages),1)
        self.assertIn('popdown',self.app.log.get('1.0','end'))
    def test_open_native_combobox_does_not_stop_monitor(self):
        self.app.tabs.select(3)
        self.root.update()
        self.root.tk.call('ttk::combobox::Post',str(self.app.node_combo))
        try:
            self.app.events.put(self.status)
            self.app.events.put({'type':'frame','id':291,'data':'01 02','dlc':2})
            self.app._process_events()
            self.assertEqual(len(self.app.messages),1)
            self.assertNotIn('Błąd GUI',self.app.log.get('1.0','end'))
        finally:
            self.root.tk.call('ttk::combobox::Unpost',str(self.app.node_combo))

    def test_two_ready_start_and_busy_guard(self):
        self.app.link = object()
        ready = dict(self.status, node=1, ready=True, ready_mask=3, ids=[256,512])
        self.app._refresh_status(ready)
        self.assertEqual(str(self.app.start_button.cget('state')), 'normal')
        self.assertEqual(len(self.app.peer_table.get_children()), 2)
        for status in (dict(ready,node=2), dict(ready,race_active=True), dict(ready,ids=[256,256]),dict(ready,tx_pending=1),dict(ready,ids=[256,512,768,128])):
            self.app._refresh_status(status)
            self.assertEqual(str(self.app.start_button.cget('state')), 'disabled')
    def test_result_table_two_competitors(self):
        self.app._race_started({'round':1,'coordinator':1})
        r = dict(round=1,node=1,id=256,queued=True,complete=True,clean=True,peer_rx=24,expected=24,arb_lost_delta=0,tx_failed_delta=0)
        self.app._race_result(r)
        self.app._race_result(dict(r,node=2,id=512,arb_lost_delta=5))
        self.assertEqual(len(self.app.result_table.get_children()),2)
        self.assertIn('Arbitraż potwierdzony',self.app.race_summary_label.cget('text'))
        self.app._race_result(dict(r,round=0,node=2,id=512,arb_lost_delta=0))
        self.assertIn('Arbitraż potwierdzony',self.app.race_summary_label.cget('text'))

if __name__=='__main__': unittest.main()
