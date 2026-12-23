// braw_ffi.rs — Rust FFI bindings to the BRAW SDK shim.

use std::os::raw::c_char;

#[repr(C)]
pub struct BRAWHandle {
    _private: [u8; 0],
}

extern "C" {
    pub fn braw_open(path: *const c_char) -> *mut BRAWHandle;
    pub fn braw_frame_count(handle: *mut BRAWHandle) -> i32;
    pub fn braw_width(handle: *mut BRAWHandle) -> i32;
    pub fn braw_height(handle: *mut BRAWHandle) -> i32;
    pub fn braw_close(handle: *mut BRAWHandle);
}

pub struct BRAWClip {
    handle: *mut BRAWHandle,
}

impl BRAWClip {
    pub fn open(path: &str) -> Option<Self> {
        let c_path = std::ffi::CString::new(path).ok()?;
        let handle = unsafe { braw_open(c_path.as_ptr()) };
        if handle.is_null() {
            None
        } else {
            Some(Self { handle })
        }
    }

    pub fn frame_count(&self) -> i32 {
        unsafe { braw_frame_count(self.handle) }
    }

    pub fn width(&self) -> i32 {
        unsafe { braw_width(self.handle) }
    }

    pub fn height(&self) -> i32 {
        unsafe { braw_height(self.handle) }
    }
}

impl Drop for BRAWClip {
    fn drop(&mut self) {
        unsafe { braw_close(self.handle) }
    }
}
