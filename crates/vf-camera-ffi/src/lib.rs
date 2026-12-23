//! The in-process camera SDK bridges, and the tests that use them.
//!
//! # Why this is a crate of its own
//!
//! **The application used to link these libraries, and it had no use for them.** The Rust
//! bindings here are test-only, but a build script cannot tell a test build from a normal
//! one, so the link flags had to be unconditional -- which meant the shipping application
//! loaded two C++ camera SDKs, ran their static initialisers at load, and could not start at
//! all on a machine without the SDKs installed.
//!
//! Moving the bindings here takes the link out of the application entirely. The application
//! now starts on a machine with no camera SDK at all, and the SDKs are loaded only when
//! these tests ask for them.
//!
//! # The bridge
//!
//! `r3d` is a C wrapper around RED's C++ SDK, and `braw` is Blackmagic's own. Both are
//! built separately and installed alongside the SDK they wrap; the build script finds them
//! and links them, and says so with a cfg so that a machine without them is a machine
//! whose tests are skipped rather than a machine whose build breaks.

#![cfg(target_os = "macos")]

pub mod braw_ffi;
pub mod r3d_ffi;
