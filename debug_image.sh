#!/bin/bash
cd /Users/juan/code/tpres

echo "=== Debug: Extract and save the rendered image ==="
echo

.venv/bin/python << 'EOFPY'
import sys
sys.path.insert(0, 'src')
from tpres.deck.parser import parse_deck
from tpres.present.session import Session
from tpres.gfx.protocol import FrameEncoder, get_protocol, Renderer
from PIL import Image
from io import BytesIO
import base64

deck = parse_deck('examples/diagrams.md')
session = Session(deck, width=80, height=24, style_name='default')
session._jump_to(2)

canvas = session.current_canvas()

if hasattr(canvas, '_images') and canvas._images:
    blit = canvas._images[0]
    img = blit.image
    
    print(f"Image raster: {img.width}x{img.height} pixels")
    
    # Convert to PNG and save
    pil_img = Image.frombytes('RGBA', (img.width, img.height), img.pixels)
    pil_img.save('/tmp/tpres_slide2_image.png')
    print("Saved to: /tmp/tpres_slide2_image.png")
    
    # Also check what we're sending to the terminal
    encoder = FrameEncoder(protocol=get_protocol(session.gfx.protocol), tmux=session.gfx.tmux)
    renderer = Renderer(encoder)
    output = renderer.draw(canvas, None)
    
    # Find the OSC 1337 sequence
    osc_start = output.find(b'\x1b]1337;File=')
    osc_end = output.find(b'\x07', osc_start)
    
    if osc_start >= 0 and osc_end >= 0:
        sequence = output[osc_start:osc_end+1]
        colon_idx = sequence.find(b':')
        meta = sequence[:colon_idx].decode('utf-8')
        payload = sequence[colon_idx+1:-1]
        
        print(f"\nOSC 1337 metadata:")
        print(meta)
        
        # Decode and save the payload
        decoded = base64.b64decode(payload)
        with open('/tmp/tpres_oscpayload.png', 'wb') as f:
            f.write(decoded)
        print(f"\nPayload saved to: /tmp/tpres_oscpayload.png")
        print(f"Payload size: {len(decoded)} bytes")
        
        # Verify it's a valid PNG
        check = Image.open('/tmp/tpres_oscpayload.png')
        print(f"PNG dimensions: {check.width}x{check.height}")
        print(f"PNG mode: {check.mode}")
else:
    print("No image found in canvas!")
EOFPY

echo
echo "=== Next steps ==="
echo "1. Open /tmp/tpres_slide2_image.png and /tmp/tpres_oscpayload.png"
echo "2. Compare them - they should be identical"
echo "3. If both look correct, the issue is in terminal rendering"
echo "4. Try: tpres present examples/diagrams.md"
echo "5. Navigate to slide 2 and take a screenshot"
echo
