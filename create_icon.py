import os
from PIL import Image, ImageDraw

def create_store_icon(output_path="assets/icon.ico"):
    os.makedirs(os.path.dirname(output_path), exist_ok=True)
    
    # Base canvas 256x256
    size = (256, 256)
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    
    # 1. Background rounded container (Dark Slate / Deep Navy #0F172A)
    draw.rounded_rectangle([(10, 10), (246, 246)], radius=48, fill=(15, 23, 42, 255), outline=(56, 189, 248, 255), width=6)
    
    # 2. Store Roof / Awning (Sky Blue & Teal Stripes)
    # Awning base: y from 45 to 90
    awning_points = [(40, 75), (55, 45), (201, 45), (216, 75)]
    draw.polygon(awning_points, fill=(2, 132, 199, 255))
    
    # Stripes
    stripe_w = 22
    for i, x in enumerate(range(50, 206, stripe_w)):
        col = (14, 165, 233, 255) if i % 2 == 0 else (240, 249, 255, 255)
        draw.rectangle([(x, 45), (min(x + stripe_w - 4, 206), 75)], fill=col)
        
    # Awning scalloped edge
    for x in range(50, 206, stripe_w):
        draw.pieslice([(x - 2, 65), (x + stripe_w - 2, 85)], 0, 180, fill=(2, 132, 199, 255))

    # 3. Pareto Bar Chart (Red, Amber, Teal Bars inside the store)
    # Bar 1 (Class A - Tall Red #EF4444)
    draw.rounded_rectangle([(55, 110), (95, 205)], radius=6, fill=(239, 68, 68, 255))
    # Bar 2 (Class B - Medium Amber #F59E0B)
    draw.rounded_rectangle([(108, 140), (148, 205)], radius=6, fill=(245, 158, 11, 255))
    # Bar 3 (Class C - Shorter Teal #10B981)
    draw.rounded_rectangle([(161, 165), (201, 205)], radius=6, fill=(16, 185, 129, 255))
    
    # 4. Upward Trend Growth Arrow (Golden/Yellow Line #FBBF24)
    line_pts = [(50, 155), (105, 125), (150, 110), (205, 95)]
    draw.line(line_pts, fill=(251, 191, 36, 255), width=6)
    
    # Arrow head at (205, 95)
    draw.polygon([(205, 95), (188, 92), (198, 108)], fill=(251, 191, 36, 255))
    
    # 5. Base line
    draw.line([(45, 210), (211, 210)], fill=(71, 85, 105, 255), width=4)
    
    # Save as multi-resolution icon
    icon_sizes = [(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)]
    img.save(output_path, format="ICO", sizes=icon_sizes)
    print(f"Icon created successfully at: {output_path}")

if __name__ == "__main__":
    create_store_icon()

