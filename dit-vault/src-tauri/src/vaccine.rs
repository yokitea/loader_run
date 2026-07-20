use reed_solomon_erasure::galois_8::ReedSolomon;
use serde::{Deserialize, Serialize};
use std::fs::File;
use std::io::{Read, Write};
use std::path::Path;

const DATA_SHARDS: usize = 10;
const PARITY_SHARDS: usize = 2; // 20% overhead

#[derive(Serialize, Deserialize, Debug)]
pub struct VaccineMetadata {
    pub original_size: usize,
    pub shard_size: usize,
    pub data_hashes: Vec<u32>,
    pub metadata_size: usize,
}

fn calculate_hash(data: &[u8]) -> u32 {
    let mut hasher = crc32fast::Hasher::new();
    hasher.update(data);
    hasher.finalize()
}

pub fn stamp(file_path: &str) -> Result<String, String> {
    let path = Path::new(file_path);
    let mut file = File::open(path).map_err(|e| format!("Failed to open file: {}", e))?;
    
    let mut data = Vec::new();
    file.read_to_end(&mut data).map_err(|e| format!("Failed to read file: {}", e))?;

    let original_size = data.len();

    // Pad data
    let padding = if original_size % DATA_SHARDS == 0 { 0 } else { DATA_SHARDS - (original_size % DATA_SHARDS) };
    if padding > 0 {
        data.resize(original_size + padding, 0);
    }

    let shard_size = data.len() / DATA_SHARDS;
    let rs = ReedSolomon::new(DATA_SHARDS, PARITY_SHARDS).map_err(|e| format!("RS Error: {:?}", e))?;
    
    let mut shards: Vec<Vec<u8>> = vec![vec![0u8; shard_size]; DATA_SHARDS + PARITY_SHARDS];
    let mut data_hashes = Vec::new();

    for i in 0..DATA_SHARDS {
        let start = i * shard_size;
        let end = start + shard_size;
        shards[i].copy_from_slice(&data[start..end]);
        data_hashes.push(calculate_hash(&shards[i]));
    }

    rs.encode(&mut shards).map_err(|e| format!("RS Encode Error: {:?}", e))?;

    let mut metadata = VaccineMetadata {
        original_size,
        shard_size,
        data_hashes,
        metadata_size: 0,
    };

    let metadata_json = serde_json::to_string(&metadata).map_err(|e| e.to_string())?;
    metadata.metadata_size = metadata_json.len();
    // Re-serialize with correct metadata size so we can extract it later easily. Actually we can just write length as u64 first.
    
    let parity_path = format!("{}.vaccine", file_path);
    let mut parity_file = File::create(&parity_path).map_err(|e| e.to_string())?;
    
    // Write metadata length as 8 bytes (little endian)
    let meta_len = metadata_json.len() as u64;
    parity_file.write_all(&meta_len.to_le_bytes()).map_err(|e| e.to_string())?;
    // Write metadata json
    parity_file.write_all(metadata_json.as_bytes()).map_err(|e| e.to_string())?;
    
    // Write parity shards
    for i in 0..PARITY_SHARDS {
        parity_file.write_all(&shards[DATA_SHARDS + i]).map_err(|e| e.to_string())?;
    }

    Ok(parity_path)
}

pub fn restore(file_path: &str, parity_path: &str) -> Result<String, String> {
    let path = Path::new(file_path);
    let mut file = File::open(path).map_err(|e| format!("Failed to open corrupted file: {}", e))?;
    let mut corrupted_data = Vec::new();
    file.read_to_end(&mut corrupted_data).map_err(|e| e.to_string())?;

    let p_path = Path::new(parity_path);
    let mut parity_file = File::open(p_path).map_err(|e| format!("Failed to open vaccine file: {}", e))?;
    
    let mut len_buf = [0u8; 8];
    parity_file.read_exact(&mut len_buf).map_err(|e| e.to_string())?;
    let meta_len = u64::from_le_bytes(len_buf) as usize;
    
    let mut meta_json_buf = vec![0u8; meta_len];
    parity_file.read_exact(&mut meta_json_buf).map_err(|e| e.to_string())?;
    let meta_json = String::from_utf8(meta_json_buf).map_err(|e| e.to_string())?;
    let metadata: VaccineMetadata = serde_json::from_str(&meta_json).map_err(|e| e.to_string())?;
    
    // Read parity shards
    let mut p_shards = Vec::new();
    for _ in 0..PARITY_SHARDS {
        let mut p_shard = vec![0u8; metadata.shard_size];
        parity_file.read_exact(&mut p_shard).map_err(|e| e.to_string())?;
        p_shards.push(p_shard);
    }

    // Prepare shards for RS
    let mut shards: Vec<Option<Vec<u8>>> = vec![None; DATA_SHARDS + PARITY_SHARDS];
    
    // Reconstruct corrupted data into shards and check hashes
    corrupted_data.resize(metadata.shard_size * DATA_SHARDS, 0); // Pad just in case it got truncated
    
    for i in 0..DATA_SHARDS {
        let start = i * metadata.shard_size;
        let end = start + metadata.shard_size;
        let d_shard = corrupted_data[start..end].to_vec();
        
        let hash = calculate_hash(&d_shard);
        if hash == metadata.data_hashes[i] {
            shards[i] = Some(d_shard);
        } else {
            // Corrupted or missing
            shards[i] = None;
        }
    }

    // Add parity shards
    for i in 0..PARITY_SHARDS {
        shards[DATA_SHARDS + i] = Some(p_shards[i].clone());
    }

    let rs = ReedSolomon::new(DATA_SHARDS, PARITY_SHARDS).map_err(|e| format!("RS Error: {:?}", e))?;
    rs.reconstruct(&mut shards).map_err(|e| format!("Failed to reconstruct data: {:?}", e))?;

    // Write back restored data
    let restored_path = format!("{}.restored", file_path);
    let mut restored_file = File::create(&restored_path).map_err(|e| e.to_string())?;
    
    let mut total_written = 0;
    for i in 0..DATA_SHARDS {
        let s = shards[i].as_ref().unwrap();
        let to_write = if total_written + s.len() > metadata.original_size {
            metadata.original_size - total_written
        } else {
            s.len()
        };
        restored_file.write_all(&s[0..to_write]).map_err(|e| e.to_string())?;
        total_written += to_write;
    }

    Ok(restored_path)
}
