import { useState } from 'react';
import { invoke } from '@tauri-apps/api/core';
import { open } from '@tauri-apps/plugin-dialog';

function App() {
  const [selectedFile, setSelectedFile] = useState<string | null>(null);
  const [parityFile, setParityFile] = useState<string | null>(null);
  const [status, setStatus] = useState<string>('Ready');

  const handleSelectFile = async () => {
    const file = await open({
      multiple: false,
      title: 'Select Video File',
    });
    if (file && !Array.isArray(file)) {
      setSelectedFile(file);
      setParityFile(`${file}.vaccine`);
    }
  };

  const handleStamp = async () => {
    if (!selectedFile) return;
    setStatus('Stamping... please wait.');
    try {
      const result = await invoke('vaccine_stamp', { filePath: selectedFile });
      setStatus(`Stamped! Parity saved to: ${result}`);
    } catch (e) {
      setStatus(`Error: ${e}`);
    }
  };

  const handleRestore = async () => {
    if (!selectedFile || !parityFile) return;
    setStatus('Restoring... please wait.');
    try {
      const result = await invoke('vaccine_restore', { filePath: selectedFile, parityPath: parityFile });
      setStatus(`Restored successfully! File saved to: ${result}`);
    } catch (e) {
      setStatus(`Error: ${e}`);
    }
  };

  return (
    <div className="min-h-screen bg-[#121212] text-[#e0e0e0] flex flex-col items-center justify-center p-6">
      <div className="max-w-2xl w-full bg-[#1e1e1e] border border-gray-700 rounded-xl p-8 shadow-2xl">
        <h1 className="text-4xl font-bold mb-2 text-center bg-gradient-to-r from-[#ff4500] to-orange-400 bg-clip-text text-transparent">DIT Vault</h1>
        <p className="text-center text-gray-400 mb-8 font-medium tracking-wide uppercase text-sm">RS-Studio Reborn: Data Vaccine</p>

        <div className="space-y-6">
          <div className="bg-black/30 p-6 rounded-lg border border-gray-800">
            <h2 className="text-xl font-semibold mb-4 flex items-center">
              <span className="w-8 h-8 rounded-full bg-[#ff4500]/20 text-[#ff4500] flex items-center justify-center mr-3 text-sm font-bold">1</span>
              Select Target
            </h2>
            <button 
              onClick={handleSelectFile}
              className="w-full bg-gray-800 hover:bg-gray-700 text-white font-medium py-3 px-4 rounded-lg transition-colors border border-gray-600 focus:outline-none focus:ring-2 focus:ring-[#ff4500]"
            >
              Browse File...
            </button>
            {selectedFile && (
              <div className="mt-3 text-sm text-gray-400 truncate bg-black/50 p-2 rounded">
                <span className="font-semibold text-gray-300">Selected:</span> {selectedFile}
              </div>
            )}
          </div>

          <div className="bg-black/30 p-6 rounded-lg border border-gray-800">
             <h2 className="text-xl font-semibold mb-4 flex items-center">
              <span className="w-8 h-8 rounded-full bg-[#ff4500]/20 text-[#ff4500] flex items-center justify-center mr-3 text-sm font-bold">2</span>
              Action
            </h2>
            <div className="grid grid-cols-2 gap-4">
              <button 
                onClick={handleStamp}
                disabled={!selectedFile}
                className="bg-gradient-to-r from-orange-600 to-[#ff4500] hover:from-orange-500 hover:to-orange-400 disabled:opacity-50 disabled:cursor-not-allowed text-white font-bold py-4 px-4 rounded-lg shadow-lg hover:shadow-orange-500/25 transition-all flex flex-col items-center justify-center"
              >
                <span className="text-lg">Stamp Vaccine</span>
                <span className="text-xs font-normal opacity-80 mt-1">Generate parity data</span>
              </button>

              <button 
                onClick={handleRestore}
                disabled={!selectedFile}
                className="bg-gray-800 hover:bg-gray-700 border border-gray-600 disabled:opacity-50 disabled:cursor-not-allowed text-white font-bold py-4 px-4 rounded-lg shadow-lg transition-all flex flex-col items-center justify-center"
              >
                <span className="text-lg">Resurrect</span>
                <span className="text-xs font-normal text-orange-400 mt-1">Rebuild from parity</span>
              </button>
            </div>
          </div>

          <div className="mt-8 p-4 bg-black/40 rounded-lg border-l-4 border-[#ff4500]">
            <p className="text-sm font-mono text-gray-300 break-words">{status}</p>
          </div>
        </div>
      </div>
    </div>
  );
}

export default App;
