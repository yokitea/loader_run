//! Single-pass concurrent hashing engine for xxHash64, MD5, and SHA-1.

use md5::{Digest, Md5};
use sha1::Sha1;
use std::hash::Hasher;
use twox_hash::XxHash64;

#[derive(Debug, Clone, Default)]
pub struct ChecksumResults {
    pub xxhash64: String,
    pub md5: String,
    pub sha1: Option<String>,
}

pub struct StreamHasher {
    xxhash: XxHash64,
    md5: Md5,
    sha1: Option<Sha1>,
}

impl StreamHasher {
    pub fn new(include_sha1: bool) -> Self {
        Self {
            xxhash: XxHash64::with_seed(0),
            md5: Md5::new(),
            sha1: if include_sha1 { Some(Sha1::new()) } else { None },
        }
    }

    #[inline]
    pub fn update(&mut self, chunk: &[u8]) {
        self.xxhash.write(chunk);
        self.md5.update(chunk);
        if let Some(ref mut s) = self.sha1 {
            s.update(chunk);
        }
    }

    pub fn finalize(self) -> ChecksumResults {
        let xx_val = self.xxhash.finish();
        let xx_hex = format!("{:016x}", xx_val);

        let md5_bytes = self.md5.finalize();
        let md5_hex = format!("{:x}", md5_bytes);

        let sha1_hex = self.sha1.map(|s| {
            let b = s.finalize();
            format!("{:x}", b)
        });

        ChecksumResults {
            xxhash64: xx_hex,
            md5: md5_hex,
            sha1: sha1_hex,
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_stream_hasher() {
        let mut hasher = StreamHasher::new(true);
        let data = b"SpeedFlow DIT Offload Checksum Engine";
        hasher.update(&data[0..10]);
        hasher.update(&data[10..]);
        let results = hasher.finalize();

        assert!(!results.xxhash64.is_empty());
        assert_eq!(results.xxhash64.len(), 16);
        assert_eq!(results.md5.len(), 32);
        assert!(results.sha1.is_some());
    }
}
