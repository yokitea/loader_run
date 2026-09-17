//! 3D LUT (.cube) Parser and Sampler.
//! Supports standard 17x17x17, 33x33x33, and 65x65x65 Adobe/DaVinci .cube format.

use std::fs::File;
use std::io::{BufRead, BufReader};
use std::path::Path;

#[derive(Debug, Clone)]
pub struct Lut3D {
    pub title: String,
    pub size: usize,
    pub domain_min: [f32; 3],
    pub domain_max: [f32; 3],
    pub data: Vec<[f32; 3]>,
}

impl Lut3D {
    pub fn parse_cube_file<P: AsRef<Path>>(path: P) -> Result<Self, String> {
        let file = File::open(path.as_ref()).map_err(|e| format!("Failed to open LUT file: {}", e))?;
        let reader = BufReader::new(file);

        let mut title = String::new();
        let mut size = 0usize;
        let mut domain_min = [0.0f32, 0.0, 0.0];
        let mut domain_max = [1.0f32, 1.0, 1.0];
        let mut data = Vec::new();

        for line_res in reader.lines() {
            let line = line_res.map_err(|e| format!("Read error: {}", e))?;
            let trimmed = line.trim();

            if trimmed.is_empty() || trimmed.starts_with('#') {
                continue;
            }

            if trimmed.starts_with("TITLE") {
                let parts: Vec<&str> = trimmed.splitn(2, ' ').collect();
                if parts.len() == 2 {
                    title = parts[1].trim_matches('"').to_string();
                }
                continue;
            }

            if trimmed.starts_with("LUT_3D_SIZE") {
                let parts: Vec<&str> = trimmed.split_whitespace().collect();
                if parts.len() >= 2 {
                    size = parts[1].parse().map_err(|e| format!("Invalid LUT size: {}", e))?;
                    data.reserve(size * size * size);
                }
                continue;
            }

            if trimmed.starts_with("DOMAIN_MIN") {
                let parts: Vec<&str> = trimmed.split_whitespace().collect();
                if parts.len() >= 4 {
                    domain_min[0] = parts[1].parse().unwrap_or(0.0);
                    domain_min[1] = parts[2].parse().unwrap_or(0.0);
                    domain_min[2] = parts[3].parse().unwrap_or(0.0);
                }
                continue;
            }

            if trimmed.starts_with("DOMAIN_MAX") {
                let parts: Vec<&str> = trimmed.split_whitespace().collect();
                if parts.len() >= 4 {
                    domain_max[0] = parts[1].parse().unwrap_or(1.0);
                    domain_max[1] = parts[2].parse().unwrap_or(1.0);
                    domain_max[2] = parts[3].parse().unwrap_or(1.0);
                }
                continue;
            }

            // Numeric RGB values
            let tokens: Vec<&str> = trimmed.split_whitespace().collect();
            if tokens.len() == 3 {
                if let (Ok(r), Ok(g), Ok(b)) = (tokens[0].parse::<f32>(), tokens[1].parse::<f32>(), tokens[2].parse::<f32>()) {
                    data.push([r, g, b]);
                }
            }
        }

        if size == 0 {
            return Err("Missing LUT_3D_SIZE header in .cube file".to_string());
        }

        let expected_samples = size * size * size;
        if data.len() != expected_samples {
            return Err(format!("Corrupt .cube file: expected {} entries, found {}", expected_samples, data.len()));
        }

        Ok(Self {
            title,
            size,
            domain_min,
            domain_max,
            data,
        })
    }

    /// Trilinear interpolation sample
    pub fn sample(&self, rgb: [f32; 3]) -> [f32; 3] {
        let s = self.size as f32;
        let r = ((rgb[0] - self.domain_min[0]) / (self.domain_max[0] - self.domain_min[0])).clamp(0.0, 1.0) * (s - 1.0);
        let g = ((rgb[1] - self.domain_min[1]) / (self.domain_max[1] - self.domain_min[1])).clamp(0.0, 1.0) * (s - 1.0);
        let b = ((rgb[2] - self.domain_min[2]) / (self.domain_max[2] - self.domain_min[2])).clamp(0.0, 1.0) * (s - 1.0);

        let r0 = r.floor() as usize;
        let r1 = (r0 + 1).min(self.size - 1);
        let g0 = g.floor() as usize;
        let g1 = (g0 + 1).min(self.size - 1);
        let b0 = b.floor() as usize;
        let b1 = (b0 + 1).min(self.size - 1);

        let dr = r - r0 as f32;
        let dg = g - g0 as f32;
        let db = b - b0 as f32;

        let idx = |red: usize, green: usize, blue: usize| -> usize {
            red + green * self.size + blue * self.size * self.size
        };

        let c000 = self.data[idx(r0, g0, b0)];
        let c100 = self.data[idx(r1, g0, b0)];
        let c010 = self.data[idx(r0, g1, b0)];
        let c110 = self.data[idx(r1, g1, b0)];
        let c001 = self.data[idx(r0, g0, b1)];
        let c101 = self.data[idx(r1, g0, b1)];
        let c011 = self.data[idx(r0, g1, b1)];
        let c111 = self.data[idx(r1, g1, b1)];

        let mut out = [0.0f32; 3];
        for i in 0..3 {
            let c00 = c000[i] * (1.0 - dr) + c100[i] * dr;
            let c10 = c010[i] * (1.0 - dr) + c110[i] * dr;
            let c01 = c001[i] * (1.0 - dr) + c101[i] * dr;
            let c11 = c011[i] * (1.0 - dr) + c111[i] * dr;

            let c0 = c00 * (1.0 - dg) + c10 * dg;
            let c1 = c01 * (1.0 - dg) + c11 * dg;

            out[i] = c0 * (1.0 - db) + c1 * db;
        }

        out
    }
}
