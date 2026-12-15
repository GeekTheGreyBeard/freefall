//! Only named XComposite pixmaps supply Private pixels. XRes checks the
//! client-provided _NET_WM_PID against the server's local peer credentials.
use super::*;
use std::{fs::File, io::Read};
use x11rb::{
    connection::Connection,
    protocol::{
        composite::{ConnectionExt as _, Redirect},
        res::{ClientIdMask, ClientIdSpec, ConnectionExt as _},
        shm::ConnectionExt as _,
        xproto::*,
    },
    rust_connection::RustConnection,
};

type ResultX<T> = Result<T, Box<dyn std::error::Error>>;

pub(super) struct X11 {
    conn: RustConnection,
    root: Window,
    bounds: Rect,
    pid_atom: Atom,
    list_atom: Atom,
    private: Option<(TargetBinding, Vec<Window>)>,
    stopped: bool,
}

impl X11 {
    pub fn open() -> Result<Self, String> {
        Self::connect().map_err(|e| format!("Cannot open X11 capture. Check DISPLAY and Xauthority. {e}"))
    }

    fn connect() -> ResultX<Self> {
        let (conn, index) = x11rb::connect(None)?;
        let screen = &conn.setup().roots[index];
        let root = screen.root;
        let g = conn.get_geometry(root)?.reply()?;
        let bounds = [0, 0, g.width.into(), g.height.into()];
        let pid_atom = conn.intern_atom(false, b"_NET_WM_PID")?.reply()?.atom;
        let list_atom = conn.intern_atom(false, b"_NET_CLIENT_LIST_STACKING")?.reply()?.atom;
        Ok(Self { conn, root, bounds, pid_atom, list_atom, private: None, stopped: false })
    }

    fn inspect(&self, id: Window) -> ResultX<WindowInfo> {
        let c = &self.conn;
        let a = c.get_window_attributes(id)?.reply()?;
        if a.map_state != MapState::VIEWABLE { return Err("Window is hidden".into()); }
        let pid = c.get_property(false, id, self.pid_atom, AtomEnum::CARDINAL, 0, 1)?.reply()?
            .value32().and_then(|mut v| v.next()).ok_or("Missing window process")?;
        let spec = ClientIdSpec { client: id, mask: ClientIdMask::LOCAL_CLIENT_PID };
        let ids = c.res_query_client_ids(&[spec])?.reply()?;
        if pid == 0 || !ids.ids.iter().any(|i| i.value.as_slice() == [pid]) {
            return Err("Unverified X11 window owner".into());
        }
        let start_time = ProcProbe.start_time(pid).ok_or("Window process exited")?;
        let g = c.get_geometry(id)?.reply()?;
        let pos = c.translate_coordinates(id, self.root, 0, 0)?.reply()?;
        Ok(WindowInfo {
            owner: TargetBinding { pid, start_time },
            rect: [pos.dst_x.into(), pos.dst_y.into(), g.width.into(), g.height.into()],
            on_screen: true,
        })
    }

    fn list(&self) -> ResultX<Vec<(Window, WindowInfo)>> {
        let c = &self.conn;
        c.res_query_version(1, 2)?.reply()?;
        let list = c.get_property(false, self.root, self.list_atom, AtomEnum::WINDOW, 0, 16384)?.reply()?;
        let ids: Vec<_> = match list.value32() {
            Some(v) => v.collect(),
            None => c.query_tree(self.root)?.reply()?.children,
        };
        Ok(ids.into_iter().filter_map(|id| self.inspect(id).ok().map(|w| (id, w))).collect())
    }

    fn shared(&self, w: u16, h: u16) -> ResultX<Vec<u8>> {
        let c = &self.conn;
        let size = u32::from(w) * u32::from(h) * 4;
        c.shm_query_version()?.reply()?;
        let seg = c.generate_id()?;
        let reply = c.shm_create_segment(seg, size, false)?.reply()?;
        let result = c.shm_get_image(self.root, 0, 0, w, h, u32::MAX, ImageFormat::Z_PIXMAP.into(), seg, 0)?.reply();
        c.shm_detach(seg)?.check()?;
        if result?.size != size { return Err("Unexpected XShm stride".into()); }
        let mut raw = vec![0; size as usize];
        File::from(reply.shm_fd).read_exact(&mut raw)?;
        Ok(raw)
    }

    fn pixels(&self, id: Drawable, w: u16, h: u16) -> ResultX<Vec<u8>> {
        let c = &self.conn;
        let depth = c.get_geometry(id)?.reply()?.depth;
        if !matches!(depth, 24 | 32) || c.setup().image_byte_order != ImageOrder::LSB_FIRST
            || !c.setup().pixmap_formats.iter().any(|p| p.depth == depth && p.bits_per_pixel == 32)
        {
            return Err("X11 capture needs a 24/32-bit little-endian visual".into());
        }
        let bytes = if id == self.root { self.shared(w,h).ok() } else { None };
        let raw = match bytes {
            Some(data) => data,
            None => c.get_image(ImageFormat::Z_PIXMAP, id, 0, 0, w, h, u32::MAX)?.reply()?.data,
        };
        if raw.len() != w as usize * h as usize * 4 { return Err("Unexpected X11 image size".into()); }
        let mut rgb = Vec::with_capacity(raw.len()/4*3);
        for p in raw.chunks_exact(4) { rgb.extend_from_slice(&[p[2],p[1],p[0]]); }
        Ok(rgb)
    }

    fn window_pixels(&self, id: Window, expected: &WindowInfo) -> ResultX<Vec<u8>> {
        let c = &self.conn;
        c.composite_query_version(0, 4)?.reply()?;
        let pixmap = c.generate_id()?;
        c.composite_redirect_window(id, Redirect::AUTOMATIC)?.check()?;
        let result = (|| -> ResultX<Vec<u8>> {
            c.composite_name_window_pixmap(id, pixmap)?.check()?;
            let g = c.get_geometry(pixmap)?.reply()?;
            let result = if self.inspect(id)? == *expected
                && [f64::from(g.width), f64::from(g.height)] == expected.rect[2..]
                && u32::from(g.width)*u32::from(g.height) <= 64_000_000
            {
                self.pixels(pixmap, g.width, g.height)
            } else { Err("Window changed during capture".into()) };
            c.free_pixmap(pixmap)?.check()?;
            result
        })();
        c.composite_unredirect_window(id, Redirect::AUTOMATIC)?.check()?;
        result
    }

    fn frame(&mut self, plan: &CapturePlan) -> ResultX<Frame> {
        let [x,y,w,h] = region(plan)?;
        let list = if plan.keep.is_some() { self.list()? } else { Vec::new() };
        let windows: Vec<_> = list.iter().map(|(_,w)| w.clone()).collect();
        let binding = owner(plan, self.bounds, &windows)?;
        let rgb = if let Some(b) = binding {
            // Do not silently switch to a replacement window of the same app.
            let mut ids: Vec<_> = list.iter().filter(|(_,win)| win.owner == b)
                .map(|(id,_)| *id).collect();
            ids.sort_unstable();
            if self.private.get_or_insert((b, ids.clone())) != &(b, ids) {
                return Err("The selected X11 windows changed. Restart Private mode.".into());
            }
            let mut canvas = vec![0; (w*h*3) as usize];
            for (id, win) in list.iter().filter(|(_,win)| win.owner == b) {
                let [left,top,width,height] = win.rect.map(|v| v as i32);
                let start = x.max(left);
                let end = (x+w).min(left+width);
                if end <= start || top >= y+h || top+height <= y { continue; }
                let pixels = self.window_pixels(*id, win)?;
                let len = ((end-start)*3) as usize;
                for row in y.max(top)..(y+h).min(top+height) {
                    let src = ((row-top)*width + start-left) as usize * 3;
                    let dst = ((row-y)*w + start-x) as usize * 3;
                    canvas[dst..dst+len].copy_from_slice(&pixels[src..src+len]);
                }
            }
            canvas
        } else { self.pixels(self.root, w as u16, h as u16)? };
        let mut jpeg = Vec::new();
        jpeg_encoder::Encoder::new(&mut jpeg, 85)
            .encode(&rgb, w as u16, h as u16, jpeg_encoder::ColorType::Rgb)?;
        // A window can close while another window is being copied or the
        // combined image is being encoded. Recheck before releasing pixels.
        if let Some(b) = binding {
            for (id, win) in list.iter().filter(|(_, win)| win.owner == b) {
                if self.inspect(*id)? != *win { return Err("Window closed or moved".into()); }
            }
            if !target_alive(b) { return Err("Window process exited".into()); }
        }
        Ok(Frame { jpeg, width:w as u32, height:h as u32, owner:binding })
    }
}

impl Capture for X11 {
    fn displays(&self) -> Vec<DisplayInfo> { vec![info(self.bounds)] }
    fn display_bounds(&self, display: u32) -> Option<[f64;4]> {
        (display == 1).then(|| self.bounds.map(f64::from))
    }
    fn windows(&self) -> Vec<WindowInfo> {
        self.list().unwrap_or_default().into_iter().map(|(_,w)| w).collect()
    }
    fn grab(&mut self, display: u32, plan: &CapturePlan) -> Result<Frame, String> {
        if display != 1 { return Err("Unknown display".into()); }
        if self.stopped || (self.private.is_some() && plan.keep.is_none()) {
            return Err("Private capture stopped. Restart the session.".into());
        }
        let result = self.frame(plan).map_err(|e| format!("Cannot capture X11 source: {e}"));
        if plan.keep.is_some() && result.is_err() { self.stopped = true; }
        result
    }
}

#[test]
#[ignore = "run with xvfb-run only"]
fn fixture() -> ResultX<()> {
    use x11rb::wrapper::ConnectionExt as _;
    let mut cap = X11::open()?;
    let [_,_,w,h] = cap.bounds;
    assert_eq!(cap.shared(w as u16,h as u16)?.len(), (w*h*4) as usize);
    let full = CapturePlan { region:cap.bounds.map(f64::from), keep:None, windows:None };
    assert!(cap.grab(1,&full)?.jpeg.starts_with(&[255,216]));
    let (c, _) = x11rb::connect(None)?;
    let id = c.generate_id()?;
    c.create_window(0,id,cap.root,30,30,100,80,0,WindowClass::INPUT_OUTPUT,0,
                    &CreateWindowAux::new().background_pixel(0xff0000))?.check()?;
    c.change_property32(PropMode::REPLACE,id,cap.pid_atom,AtomEnum::CARDINAL,&[std::process::id()])?.check()?;
    c.map_window(id)?.check()?;
    // The root sees an opaque blue occluder. The target pixmap must stay red.
    let cover = c.generate_id()?;
    c.create_window(0,cover,cap.root,30,30,100,80,0,WindowClass::INPUT_OUTPUT,0,
                    &CreateWindowAux::new().background_pixel(0x0000ff))?.check()?;
    c.change_property32(PropMode::REPLACE,cover,cap.pid_atom,AtomEnum::CARDINAL,&[1])?.check()?;
    c.map_window(cover)?.check()?;
    assert!(cap.inspect(cover).is_err());
    let root = cap.shared(w as u16, h as u16)?;
    let offset = ((30*w+30)*4) as usize;
    assert_eq!(&root[offset..offset+3], &[255,0,0]); // BGRX
    let win = cap.inspect(id)?;
    let scope = CaptureScope::Private { display:1, binding:win.owner, name:"fixture".into() };
    let plan = plan_capture(&scope, full.region, &cap.windows()).unwrap();
    let private = cap.grab(1,&plan)?;
    assert_eq!(private.owner, Some(win.owner));
    assert_eq!((private.width,private.height),(116,96));
    assert_eq!(&cap.window_pixels(id,&win)?[..3], &[255,0,0]);
    c.destroy_window(id)?.check()?;
    assert!(cap.grab(1,&plan).is_err());
    assert!(cap.grab(1,&full).is_err());
    Ok(())
}
