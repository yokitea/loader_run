const destDir = "/Volumes/krupuk/loader_run";
const b64 = btoa(destDir).replace(/\+/g, '-').replace(/\//g, '_');
console.log(b64);
