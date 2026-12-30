// Coordinates are half-open in the rendered raster. Rotate 90 degrees clockwise.
#include <algorithm>
#include <cstdio>
#include <cstdlib>
#include <iostream>
#include <stdexcept>
#include <string>
#include <vector>
#include <jpeglib.h>
#include <png.h>

namespace {
int width, height;
std::vector<unsigned char> pixels;

void load(int page) {
    char path[100];
    std::snprintf(path, sizeof(path), "pages/p-%04d.png", page);
    png_image image{};
    image.version = PNG_IMAGE_VERSION;
    if (!png_image_begin_read_from_file(&image, path))
        throw std::runtime_error(path);
    width = image.width;
    height = image.height;
    image.format = PNG_FORMAT_RGB;
    pixels.resize(size_t(width) * height * 3);
    if (!png_image_finish_read(&image, nullptr, pixels.data(), 0, nullptr))
        throw std::runtime_error(image.message);
    png_image_free(&image);
}

// Inspect the original raster before text masking can erase an arrowhead.
// Require an uninterrupted shaft and two receding wings at just one end.
void arrows() {
    auto ink=[](int x,int y) {
        auto v=&pixels[(size_t(y)*width+x)*3];
        return std::min({v[0],v[1],v[2]})<235;
    };
    for (int y=5; y<height-5; ++y) {
        for (int x=0; x<width;) {
            if (!ink(x,y)) { ++x; continue; }
            int left=x;
            while (x<width && ink(x,y)) ++x;
            int right=x-1;
            if (left<2 || right>=width-2 || x-left<16 || x-left>100) continue;
            auto tip=[&](int end, int step) {
                for (int sign: {-1,1}) {
                    for (int d=1; d<=4; ++d) {
                        int k=-1;
                        while (k<=6 && !ink(end+step*k,y+sign*d)) ++k;
                        if (k>6 || k<d-2 || k>d+2) return false;
                    }
                }
                return true;
            };
            bool l=tip(left,1),r=tip(right,-1);
            if (l==r) continue;
            bool clear=true;
            for (int i=left; i<=right; ++i) {
                if (l ? i-left<7 : right-i<7) continue;
                if (ink(i,y-2) || ink(i,y+2)) { clear=false; break; }
            }
            if (clear) std::cout << "arrow " << left << " " << y << " " << x
                                 << (l ? " left" : " right") << "\n";
        }
    }
}

// Only used for generic PDFs. Mask text extents, then join nearby ink rows.
void graphics() {
    int x,y,r,b;
    while (std::cin >> x >> y >> r >> b) {
        int left=std::clamp(x-2,0,width), right=std::clamp(r+2,0,width);
        if (left>=right) continue;
        for (int row=std::max(y-2,0); row<std::min(b+2,height); ++row) {
            auto start=pixels.begin()+size_t(row)*width*3;
            std::fill(start+left*3, start+right*3, 255);
        }
    }
    int first=-1,last=-1,left=width,right=0;
    auto emit=[&]() {
        if (first>=0)
            std::cout << left << " " << first << " " << right << " " << last+1 << "\n";
        first=-1; left=width; right=0;
    };
    for (int row=0; row<height; ++row) {
        if (first>=0 && row-last>12) emit();
        for (int col=0; col<width; ++col) {
            auto v=&pixels[(size_t(row)*width+col)*3];
            if (std::min({v[0],v[1],v[2]})>=245) continue;
            if (first<0) first=row;
            last=row;
            left=std::min(left,col);
            right=std::max(right,col+1);
        }
    }
    emit();
}

void scan(int page) {
    char dest[100];
    std::snprintf(dest, sizeof(dest), "rows/%04d.txt", page);
    std::string tmp = std::string(dest) + ".tmp";
    FILE* fp = std::fopen(tmp.c_str(), "w");
    if (!fp) throw std::runtime_error(tmp);
    for (int y=0; y<height; ++y) {
        int left=width, right=-1, count=0;
        for (int x=0; x<width; ++x) {
            auto v = &pixels[(y*width+x)*3];
            if (std::min({v[0],v[1],v[2]}) < 198) {
                left = std::min(left,x);
                right = x;
                ++count;
            }
        }
        if (std::fprintf(fp,"%d %d %d\n",left,right,count)<0)
            throw std::runtime_error(tmp);
    }
    if (std::fclose(fp) || std::rename(tmp.c_str(), dest))
        throw std::runtime_error(dest);
}

void jpeg(const std::string& path, int w, int h, std::vector<unsigned char>& rgb) {
    FILE* fp = std::fopen(path.c_str(),"wb");
    if (!fp) throw std::runtime_error(path);
    jpeg_compress_struct compressor{};
    jpeg_error_mgr errors{};
    compressor.err = jpeg_std_error(&errors);
    jpeg_create_compress(&compressor);
    jpeg_stdio_dest(&compressor,fp);
    compressor.image_width=w;
    compressor.image_height=h;
    compressor.input_components=3;
    compressor.in_color_space=JCS_RGB;
    jpeg_set_defaults(&compressor);
    jpeg_set_quality(&compressor,92,true);
    compressor.optimize_coding=true;
    compressor.comp_info[0].h_samp_factor=compressor.comp_info[0].v_samp_factor=1;
    jpeg_start_compress(&compressor,true);
    while (compressor.next_scanline < compressor.image_height) {
        auto row = &rgb[compressor.next_scanline*3*w];
        jpeg_write_scanlines(&compressor,&row,1);
    }
    jpeg_finish_compress(&compressor);
    jpeg_destroy_compress(&compressor);
    if (std::fclose(fp)) throw std::runtime_error(path);
}

void save(std::string path, int left, int top, int right, int bottom, bool rotate, const std::string& format) {
    if (left<0 || top<0 || right>width || bottom>height || left>=right || top>=bottom)
        throw std::invalid_argument("Invalid crop: "+path);
    int w=right-left, h=bottom-top;
    if (rotate) std::swap(w,h);
    std::vector<unsigned char> rgb(w*h*3), idx(w*h), pal(256*3);
    int colorful=0;
    // 40 gray levels for type, plus a 6 x 6 x 6 RGB cube for line drawings.
    for (int y=0; y<h; ++y) {
        for (int x=0; x<w; ++x) {
            int i=y*w+x;
            auto v=&pixels[3*(rotate ? ((bottom-1-x)*width+left+y) : ((top+y)*width+left+x))];
            std::copy(v,v+3,&rgb[i*3]);
            int r=v[0], g=v[1], b=v[2];
            if (std::max({r,g,b})-std::min({r,g,b})<10) {
                idx[i]=std::min(39,((r+g+b)*39+382)/765);
            } else {
                idx[i]=40+36*((r+25)/51)+6*((g+25)/51)+(b+25)/51;
                ++colorful;
            }
        }
    }
    for (int i=0; i<40; ++i)
        for (int j=0; j<3; ++j) pal[i*3+j]=(i*255+19)/39;
    for (int i=0; i<216; ++i) {
        pal[(i+40)*3]=i/36*51;
        pal[(i+40)*3+1]=i/6%6*51;
        pal[(i+40)*3+2]=i%6*51;
    }
    if (format=="jpeg" || (format=="auto" && colorful>w*h*.06)) {
        path+=".jpg";
        jpeg(path,w,h,rgb);
    } else {
        path+=".png";
        png_image im{};
        im.version=PNG_IMAGE_VERSION;
        im.width=w;
        im.height=h;
        im.format=PNG_FORMAT_RGB_COLORMAP;
        im.colormap_entries=256;
        if (!png_image_write_to_file(&im,path.c_str(),0,idx.data(),0,pal.data()))
            throw std::runtime_error(im.message);
    }
    std::cout << path << " " << w << " " << h << std::endl;
}
} // namespace

int main(int argc,char** argv) try {
    if (argc==3 && std::string(argv[1])=="--graphics") {
        load(std::stoi(argv[2]));
        arrows();
        graphics();
        return 0;
    }
    if (argc==3 && std::string(argv[1])=="--white") {
        load(std::stoi(argv[2]));
        bool white = std::all_of(pixels.begin(), pixels.end(), [](unsigned char c) { return c==255; });
        std::cout << (white ? "white" : "ink") << std::endl;
        return 0;
    }
    if (argc>1) {
        for (int i=1; i<argc; ++i) {
            const int page=std::stoi(argv[i]);
            load(page);
            scan(page);
        }
        return 0;
    }
    int page,left,top,right,bottom,rot,last=0;
    std::string name, format;
    while (std::cin >> page >> name >> left >> top >> right >> bottom >> rot >> format) {
        if (page!=last) load(page);
        last=page;
        save(name,left,top,right,bottom,rot,format);
    }
    return std::cin.eof() ? 0 : 1;
} catch(const std::exception& err) {
    std::cerr << err.what() << std::endl;
    return 1;
}
