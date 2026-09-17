//! ASC MHL (Media Hash List) v2 Generation for DIT offload integrity manifests.
//! Reference standard: ASC MHL Directory Specification v2.0.

use chrono::Utc;
use serde::{Deserialize, Serialize};

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct MhlFileEntry {
    pub relative_path: String,
    pub size_bytes: u64,
    pub xxhash64: String,
    pub md5: String,
    pub sha1: Option<String>,
}

pub struct MhlManifestOptions {
    pub creator_tool: String,
    pub hostname: String,
}

impl Default for MhlManifestOptions {
    fn default() -> Self {
        Self {
            creator_tool: "LoaderFlow Studio v2".to_string(),
            hostname: "DIT-CART-01".to_string(),
        }
    }
}

pub fn generate_ascmhl_v2(entries: &[MhlFileEntry], opts: &MhlManifestOptions) -> String {
    let now = Utc::now().to_rfc3339();
    let mut xml = String::new();

    xml.push_str("<?xml version=\"1.0\" encoding=\"UTF-8\"?>\n");
    xml.push_str("<hashlist version=\"2.0\" xmlns=\"urn:ASC:MHL:v2.0\">\n");
    xml.push_str("  <creatorinfo>\n");
    xml.push_str(&format!("    <creationdate>{}</creationdate>\n", now));
    xml.push_str(&format!("    <host>{}</host>\n", escape_xml(&opts.hostname)));
    xml.push_str(&format!("    <tool>{}</tool>\n", escape_xml(&opts.creator_tool)));
    xml.push_str("  </creatorinfo>\n");
    xml.push_str("  <hashes>\n");

    for entry in entries {
        xml.push_str("    <hash>\n");
        xml.push_str(&format!(
            "      <path size=\"{}\">{}</path>\n",
            entry.size_bytes,
            escape_xml(&entry.relative_path)
        ));
        xml.push_str(&format!("      <xxhash64>{}</xxhash64>\n", entry.xxhash64));
        xml.push_str(&format!("      <md5>{}</md5>\n", entry.md5));
        if let Some(ref sha) = entry.sha1 {
            xml.push_str(&format!("      <sha1>{}</sha1>\n", sha));
        }
        xml.push_str("    </hash>\n");
    }

    xml.push_str("  </hashes>\n");
    xml.push_str("</hashlist>\n");

    xml
}

fn escape_xml(s: &str) -> String {
    s.replace('&', "&amp;")
        .replace('<', "&lt;")
        .replace('>', "&gt;")
        .replace('"', "&quot;")
        .replace('\'', "&apos;")
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_ascmhl_generation() {
        let entries = vec![
            MhlFileEntry {
                relative_path: "A001_C001_RAW.mov".to_string(),
                size_bytes: 1048576,
                xxhash64: "0123456789abcdef".to_string(),
                md5: "d41d8cd98f00b204e9800998ecf8427e".to_string(),
                sha1: None,
            }
        ];

        let xml = generate_ascmhl_v2(&entries, &MhlManifestOptions::default());
        assert!(xml.contains("<hashlist version=\"2.0\" xmlns=\"urn:ASC:MHL:v2.0\">"));
        assert!(xml.contains("<xxhash64>0123456789abcdef</xxhash64>"));
        assert!(xml.contains("<path size=\"1048576\">A001_C001_RAW.mov</path>"));
    }
}
