import os
import sys
import json
import click
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from rich.table import Table

# Add project root to path to allow absolute imports
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from cli.utils import add_ffmpeg_to_path, generate_proxy_filename, clean_ffmpeg_lut
from cli.ingest import scan_and_ingest
from cli.transcoder import transcode_video, grab_still_from_proxy
from cli.exporters import export_json, export_edl, export_html_report, export_fcpxml, export_aaf, export_pdf_report

console = Console()

@click.group()
def cli():
    """LoaderFlow: On-set DIT/Loader desktop assistant and NLE connector."""
    # Ensure FFmpeg is available on PATH for all CLI subcommands
    add_ffmpeg_to_path()

@cli.command()
@click.argument("src", type=click.Path(exists=True, file_okay=False))
@click.argument("dest", type=click.Path(file_okay=False))
def ingest(src, dest):
    """Scans camera card at SRC and copies to DEST with MD5 verification."""
    console.print(f"[bold green]Starting ingestion from:[/bold green] {src}")
    console.print(f"[bold green]Destination:[/bold green] {dest}")

    # Use Rich Progress bar for interactive display
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=console
    ) as progress:
        
        main_task = progress.add_task("Ingesting card...", total=100)
        
        def progress_cb(filename, current, total, phase):
            # Calculate percentage
            percent_per_file = 100 / total
            copied_percent = (current - 1) * percent_per_file
            if phase == "copying":
                progress.update(main_task, description=f"Copying {filename} ({current}/{total})", completed=copied_percent + (percent_per_file * 0.5))
            else:
                progress.update(main_task, description=f"Analyzing {filename} ({current}/{total})", completed=current * percent_per_file)

        try:
            clips = scan_and_ingest(src, dest, progress_cb)
            if not clips:
                console.print("[yellow]No video clips found in source directory.[/yellow]")
                return

            # Save initial metadata.json in the destination folder
            metadata_path = os.path.join(dest, "metadata.json")
            export_json(clips, metadata_path)
            
            console.print(f"\n[bold green]Ingestion complete![/bold green] Successfully copied {len(clips)} files.")
            console.print(f"MD5 Ingest Manifest generated at: [blue]{os.path.join(dest, 'ingest_manifest.md5')}[/blue]")
            
            # Print a neat summary table of the ingested clips
            table = Table(title="Ingested Clips Summary")
            table.add_column("Clip Name", style="cyan")
            table.add_column("Resolution", style="magenta")
            table.add_column("FPS", style="green")
            table.add_column("Duration", style="yellow")
            table.add_column("Start TC", style="blue")
            
            for c in clips:
                table.add_row(
                    c["name"],
                    c["resolution"],
                    f"{c['fps']:.3f}",
                    f"{c['duration_seconds']:.2f}s",
                    c["start_tc"]
                )
            console.print(table)
            
        except Exception as e:
            console.print(f"[bold red]Ingestion failed:[/bold red] {e}", err=True)
            sys.exit(1)

@cli.command()
@click.option("--dest", required=True, type=click.Path(exists=True, file_okay=False), help="Path to ingested folder containing metadata.json.")
@click.option("--clip", required=True, help="Name of the clip to tag (e.g., A001C001_260712_R3X2.mov).")
@click.option("--card", default="", help="Card identifier.")
@click.option("--scene", default="", help="Scene number/identifier (e.g., 12A).")
@click.option("--shot", default="", help="Shot number.")
@click.option("--take", default="", help="Take number.")
@click.option("--rating", type=click.Choice(["OK", "ALT", "NG", ""], case_sensitive=False), default="", help="Clip rating: OK (Good), ALT (Alternative), NG (No Good).")
@click.option("--notes", default="", help="DIT/Loader comments or notes.")
def tag(dest, clip, card, scene, shot, take, rating, notes):
    """Annotates metadata (Card, Scene, Shot, Take, Rating, Notes) for a specific clip."""
    metadata_path = os.path.join(dest, "metadata.json")
    if not os.path.exists(metadata_path):
        console.print(f"[bold red]Error:[/bold red] metadata.json not found in {dest}. Run 'ingest' first.", err=True)
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    found = False
    
    for c in clips:
        # Match by clip filename
        if c["name"] == clip or os.path.basename(c["name"]) == clip:
            if card: c["card"] = card
            if scene: c["scene"] = scene
            if shot: c["shot"] = shot
            if take: c["take"] = take
            if rating: c["rating"] = rating.upper()
            if notes: c["notes"] = notes
            found = True
            console.print(f"[bold green]Updated clip '{c['name']}':[/bold green]")
            console.print(f"  Card: {c.get('card', '')} | Scene: {c.get('scene', '')} | Shot: {c.get('shot', '')} | Take: {c.get('take', '')}")
            console.print(f"  Rating: {c.get('rating', '')} | Notes: {c.get('notes', '')}")
            break
            
    if not found:
        console.print(f"[bold yellow]Warning:[/bold yellow] Clip '{clip}' not found in metadata.json.", err=True)
        sys.exit(1)
        
    # Write back updated metadata.json
    export_json(clips, metadata_path)
    console.print("[green]Metadata saved successfully.[/green]")

@cli.command()
@click.argument("dest", type=click.Path(exists=True, file_okay=False))
@click.option("--lut", type=click.Path(exists=True, dir_okay=False), help="Path to a 3D .CUBE LUT to apply during transcode.")
@click.option("--rename", is_flag=True, help="Rename output files using clip metadata (Card_Scene_Shot_Take).")
@click.option("--quality", type=click.Choice(["proxy", "final"], case_sensitive=False), default="proxy", help="Transcode quality preset.")
def transcode(dest, lut, rename, quality):
    """Transcodes files in DEST to ProRes/DNxHR and grabs metadata stills."""
    metadata_path = os.path.join(dest, "metadata.json")
    if not os.path.exists(metadata_path):
        console.print(f"[bold red]Error:[/bold red] metadata.json not found in {dest}. Run 'ingest' first.", err=True)
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        console.print("[yellow]No clips to transcode.[/yellow]")
        return
        
    console.print(f"[bold green]Starting transcoding for {len(clips)} clips in:[/bold green] {dest}")
    
    proxy_dir = os.path.join(dest, "proxies")
    stills_dir = os.path.join(dest, "stills")
    
    os.makedirs(proxy_dir, exist_ok=True)
    os.makedirs(stills_dir, exist_ok=True)
    
    clean_lut = clean_ffmpeg_lut(lut, dest)
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console
    ) as progress:
        
        for idx, c in enumerate(clips):
            clip_name = c["name"]
            
            # Setup output file paths
            proxy_basename = generate_proxy_filename(c, rename)
            proxy_filename = f"{proxy_basename}.mov"
            proxy_path = os.path.join(proxy_dir, proxy_filename)
            
            still_filename = f"{proxy_basename}_Still.jpg"
            still_path = os.path.join(stills_dir, still_filename)
            
            # 1. Transcode to ProRes/DNxHR
            trans_task = progress.add_task(f"[{idx+1}/{len(clips)}] Transcoding {clip_name} to {quality.upper()}...", total=1)
            success = transcode_video(c["ingested_path"], proxy_path, quality)
            progress.update(trans_task, completed=1)
            
            if not success:
                console.print(f"[red]Failed to transcode {clip_name}[/red]")
                continue
                
            c["proxy_path"] = proxy_path
            
            # 2. Still grab from ProRes proxy
            still_task = progress.add_task(f"[{idx+1}/{len(clips)}] Grabbing still for {clip_name}...", total=1)
            still_success = grab_still_from_proxy(
                proxy_path=proxy_path,
                still_path=still_path,
                duration_seconds=c["duration_seconds"],
                start_tc=c["start_tc"],
                fps=c["fps"],
                clip_name=c["name"],
                scene=c.get("scene", ""),
                take=c.get("take", ""),
                rating=c.get("rating", ""),
                notes=c.get("notes", ""),
                lut_path=clean_lut
            )
            progress.update(still_task, completed=1)
            
            if still_success:
                c["still_path"] = still_path
                console.print(f"[green]Done: {clip_name} -> Proxy & Still generated.[/green]")
            else:
                console.print(f"[yellow]Done: {clip_name} -> Proxy generated, but still grab failed.[/yellow]")
                
    # Update metadata.json with proxy and still paths
    export_json(clips, metadata_path)
    
    if clean_lut and os.path.exists(clean_lut) and clean_lut != lut:
        os.remove(clean_lut)
        
    console.print("\n[bold green]Transcoding phase completed successfully![/bold green]")

@cli.command()
@click.argument("dest", type=click.Path(exists=True, file_okay=False))
def export(dest):
    """Generates EDL and HTML Shoot List reports in DEST."""
    metadata_path = os.path.join(dest, "metadata.json")
    if not os.path.exists(metadata_path):
        console.print(f"[bold red]Error:[/bold red] metadata.json not found in {dest}. Run 'ingest' first.", err=True)
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        console.print("[yellow]No clips found in metadata.json to export.[/yellow]")
        return
        
        def progress_cb(filename, current, total, phase):
            # Calculate percentage
            percent_per_file = 100 / total
            copied_percent = (current - 1) * percent_per_file
            if phase == "copying":
                progress.update(main_task, description=f"Copying {filename} ({current}/{total})", completed=copied_percent + (percent_per_file * 0.5))
            else:
                progress.update(main_task, description=f"Analyzing {filename} ({current}/{total})", completed=current * percent_per_file)

        try:
            clips = scan_and_ingest(src, dest, progress_cb)
            if not clips:
                console.print("[yellow]No video clips found in source directory.[/yellow]")
                return

            # Save initial metadata.json in the destination folder
            metadata_path = os.path.join(dest, "metadata.json")
            export_json(clips, metadata_path)
            
            console.print(f"\n[bold green]Ingestion complete![/bold green] Successfully copied {len(clips)} files.")
            console.print(f"MD5 Ingest Manifest generated at: [blue]{os.path.join(dest, 'ingest_manifest.md5')}[/blue]")
            
            # Print a neat summary table of the ingested clips
            table = Table(title="Ingested Clips Summary")
            table.add_column("Clip Name", style="cyan")
            table.add_column("Resolution", style="magenta")
            table.add_column("FPS", style="green")
            table.add_column("Duration", style="yellow")
            table.add_column("Start TC", style="blue")
            
            for c in clips:
                table.add_row(
                    c["name"],
                    c["resolution"],
                    f"{c['fps']:.3f}",
                    f"{c['duration_seconds']:.2f}s",
                    c["start_tc"]
                )
            console.print(table)
            
        except Exception as e:
            console.print(f"[bold red]Ingestion failed:[/bold red] {e}", err=True)
            sys.exit(1)

@cli.command()
@click.option("--dest", required=True, type=click.Path(exists=True, file_okay=False), help="Path to ingested folder containing metadata.json.")
@click.option("--clip", required=True, help="Name of the clip to tag (e.g., A001C001_260712_R3X2.mov).")
@click.option("--card", default="", help="Card identifier.")
@click.option("--scene", default="", help="Scene number/identifier (e.g., 12A).")
@click.option("--shot", default="", help="Shot number.")
@click.option("--take", default="", help="Take number.")
@click.option("--rating", type=click.Choice(["OK", "ALT", "NG", ""], case_sensitive=False), default="", help="Clip rating: OK (Good), ALT (Alternative), NG (No Good).")
@click.option("--notes", default="", help="DIT/Loader comments or notes.")
def tag(dest, clip, card, scene, shot, take, rating, notes):
    """Annotates metadata (Card, Scene, Shot, Take, Rating, Notes) for a specific clip."""
    metadata_path = os.path.join(dest, "metadata.json")
    if not os.path.exists(metadata_path):
        console.print(f"[bold red]Error:[/bold red] metadata.json not found in {dest}. Run 'ingest' first.", err=True)
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    found = False
    
    for c in clips:
        # Match by clip filename
        if c["name"] == clip or os.path.basename(c["name"]) == clip:
            if card: c["card"] = card
            if scene: c["scene"] = scene
            if shot: c["shot"] = shot
            if take: c["take"] = take
            if rating: c["rating"] = rating.upper()
            if notes: c["notes"] = notes
            found = True
            console.print(f"[bold green]Updated clip '{c['name']}':[/bold green]")
            console.print(f"  Card: {c.get('card', '')} | Scene: {c.get('scene', '')} | Shot: {c.get('shot', '')} | Take: {c.get('take', '')}")
            console.print(f"  Rating: {c.get('rating', '')} | Notes: {c.get('notes', '')}")
            break
            
    if not found:
        console.print(f"[bold yellow]Warning:[/bold yellow] Clip '{clip}' not found in metadata.json.", err=True)
        sys.exit(1)
        
    # Write back updated metadata.json
    export_json(clips, metadata_path)
    console.print("[green]Metadata saved successfully.[/green]")

@cli.command()
@click.argument("dest", type=click.Path(exists=True, file_okay=False))
@click.option("--lut", type=click.Path(exists=True, dir_okay=False), help="Path to a 3D .CUBE LUT to apply during transcode.")
@click.option("--rename", is_flag=True, help="Rename output files using clip metadata (Card_Scene_Shot_Take).")
@click.option("--quality", type=click.Choice(["proxy", "final"], case_sensitive=False), default="proxy", help="Transcode quality preset.")
def transcode(dest, lut, rename, quality):
    """Transcodes files in DEST to ProRes/DNxHR and grabs metadata stills."""
    metadata_path = os.path.join(dest, "metadata.json")
    if not os.path.exists(metadata_path):
        console.print(f"[bold red]Error:[/bold red] metadata.json not found in {dest}. Run 'ingest' first.", err=True)
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    if not clips:
        console.print("[yellow]No clips to transcode.[/yellow]")
        return
        
    console.print(f"[bold green]Starting transcoding for {len(clips)} clips in:[/bold green] {dest}")
    
    proxy_dir = os.path.join(dest, "proxies")
    stills_dir = os.path.join(dest, "stills")
    
    os.makedirs(proxy_dir, exist_ok=True)
    os.makedirs(stills_dir, exist_ok=True)
    
    clean_lut = clean_ffmpeg_lut(lut, dest)
    
    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console
    ) as progress:
        
        for idx, c in enumerate(clips):
            clip_name = c["name"]
            
            # Setup output file paths
            proxy_basename = generate_proxy_filename(c, rename)
            proxy_filename = f"{proxy_basename}.mov"
            proxy_path = os.path.join(proxy_dir, proxy_filename)
            
            still_filename = f"{proxy_basename}_Still.jpg"
            still_path = os.path.join(stills_dir, still_filename)
            
            # 1. Transcode to ProRes/DNxHR
            trans_task = progress.add_task(f"[{idx+1}/{len(clips)}] Transcoding {clip_name} to {quality.upper()}...", total=1)
            success = transcode_video(c["ingested_path"], proxy_path, quality)
            progress.update(trans_task, completed=1)
            
            if not success:
                console.print(f"[red]Failed to transcode {clip_name}[/red]")
                continue
                
            c["proxy_path"] = proxy_path
            
            # 2. Still grab from ProRes proxy
            still_task = progress.add_task(f"[{idx+1}/{len(clips)}] Grabbing still for {clip_name}...", total=1)
            still_success = grab_still_from_proxy(
                proxy_path=proxy_path,
                still_path=still_path,
                duration_seconds=c["duration_seconds"],
                start_tc=c["start_tc"],
                fps=c["fps"],
                clip_name=c["name"],
                scene=c.get("scene", ""),
                take=c.get("take", ""),
                rating=c.get("rating", ""),
                notes=c.get("notes", ""),
                lut_path=clean_lut
            )
            progress.update(still_task, completed=1)
            
            if still_success:
                c["still_path"] = still_path
                console.print(f"[green]Done: {clip_name} -> Proxy & Still generated.[/green]")
            else:
                console.print(f"[yellow]Done: {clip_name} -> Proxy generated, but still grab failed.[/yellow]")
                
    # Update metadata.json with proxy and still paths
    export_json(clips, metadata_path)
    
    if clean_lut and os.path.exists(clean_lut) and clean_lut != lut:
        os.remove(clean_lut)
        
    console.print("\n[bold green]Transcoding phase completed successfully![/bold green]")

@cli.command()
@click.argument("dest", type=click.Path(exists=True, file_okay=False))
def export(dest):
    """Generates EDL and HTML Shoot List reports in DEST."""
    metadata_path = os.path.join(dest, "metadata.json")
    if not os.path.exists(metadata_path):
        console.print(f"[bold red]Error:[/bold red] metadata.json not found in {dest}. Run 'ingest' first.", err=True)
        sys.exit(1)
        
    with open(metadata_path, "r") as f:
        data = json.load(f)
        
    clips = data.get("clips", [])
    project_metadata = data.get("project", {})
    if not clips:
        console.print("[yellow]No clips found in metadata.json to export.[/yellow]")
        return
        
    console.print(f"[bold green]Generating reports for folder:[/bold green] {dest}")
    
    edl_path = os.path.join(dest, "timeline.edl")
    export_edl(clips, edl_path)
    
    fcpxml_ok_path = os.path.join(dest, "timeline_ok.fcpxml")
    export_fcpxml(clips, fcpxml_ok_path, ok_only=True)
    
    fcpxml_all_path = os.path.join(dest, "timeline_all.fcpxml")
    export_fcpxml(clips, fcpxml_all_path, ok_only=False)
    
    aaf_ok_path = os.path.join(dest, "timeline_ok.aaf")
    export_aaf(clips, aaf_ok_path, ok_only=True)
    
    aaf_all_path = os.path.join(dest, "timeline_all.aaf")
    export_aaf(clips, aaf_all_path, ok_only=False)
    
    html_path = os.path.join(dest, "shoot_list_report.html")
    export_html_report(clips, html_path, project_metadata)
    
    pdf_path = os.path.join(dest, f"{project_metadata.get('title', 'Project')}_REPORT.pdf")
    export_pdf_report(clips, pdf_path, project_metadata)
    
    console.print(f"  EDL (All Clips): [blue]{edl_path}[/blue]")
    console.print(f"  FCPXML (OK Takes): [blue]{fcpxml_ok_path}[/blue]")
    console.print(f"  FCPXML (All Clips): [blue]{fcpxml_all_path}[/blue]")
    console.print(f"  AAF (OK Takes): [blue]{aaf_ok_path}[/blue]")
    console.print(f"  AAF (All Clips): [blue]{aaf_all_path}[/blue]")
    console.print(f"  HTML Report: [blue]{html_path}[/blue]")
    console.print(f"  PDF Report: [blue]{pdf_path}[/blue]")

if __name__ == "__main__":
    cli()
