#!/usr/bin/env python
# coding: utf-8

# ### Required modules

# In[1]:


# Required modules
#--------------------------------
#to run in a pure text terminal:
import matplotlib
matplotlib.use('Agg')
#--------------------------------
from netCDF4 import Dataset                                  # Read / Write NetCDF4 files
from mpl_toolkits.axes_grid1.inset_locator import inset_axes # Add a child inset axes to this existing axes.
from datetime import datetime, timedelta                     # Library to convert julian day to dd-mm-yyyy
from cpt_convert import loadCPT                              # Import the CPT convert function
from matplotlib.colors import LinearSegmentedColormap        # Linear interpolation for color maps
import matplotlib.pyplot as plt                              # Plotting library
import matplotlib.colors                                     # Matplotlib colors
import numpy as np                                           # Scientific computing with Python
import cartopy, cartopy.crs as ccrs                          # Plot maps
import cartopy.io.shapereader as shpreader                   # Import shapefiles
import time as t                                             # Time access and conversion
import math                                                  # Import math
import re                                                    # re
import glob                                                  # Unix style pathname pattern expansion
import sys                                                   # Import the "system specific parameters and functions" module
											     # Miscellaneous operating system interfaces
from os.path import dirname, abspath                         # Return a normalized absolutized version of the pathname path 
import platform                                              # To check which OS is being used
from remap import remap                                      # Import the Remap function

import traceback
from datetime import datetime
import gspread
from google.oauth2.service_account import Credentials
from googleapiclient.http import MediaFileUpload
from googleapiclient.discovery import build
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
import pickle
import os
import warnings
warnings.filterwarnings("ignore")


# ### Start the time counter

# In[2]:


print('Script started.')
start = t.time()  


# ### Main Directory

# In[3]:


GOES     = '19'
ABI_Prod = 'ABI-L2-CMIPF' #'ABI-L1b-RadF'
Sat      = f'G{GOES}'
storage  = '/data'
main     = '/home/ws-modelamiento/Produccion/Process_GOES'
in_DATA  = f'{storage}/Input/GOES/{Sat}/{ABI_Prod}/' ; os.makedirs(in_DATA, exist_ok=True)
out_DATA = f'{storage}/Output/GOES'; os.makedirs(out_DATA, exist_ok=True)
Dropbox  = '/home/ws-modelamiento/Dropbox/Dirma_Products/GOES/'; os.makedirs(Dropbox, exist_ok=True)


# In[4]:


Region   = 'Peru'
Domain  = [-86.0, -20.0, -62.0, 2.0]


# In[5]:


Bands     = ['01','02','03','04','05','06','09','13']

for Band in Bands:

    filep = []
    for filename in sorted(glob.glob(f'{in_DATA}B{Band}/OR_ABI-L2-CMIPF-M*C{Band}_G1*.nc'),reverse=True):
        filep.append(filename)

    path_ch = filep[0]

    # Image path
    path = path_ch

    #---------------------------------------------------------------------------------------------
    # Read the interval and check if this file should be processed based on the config file
    import re                        # Regular expression operations
    intervals = '00,10,20,30,40,50'  # Read the string from the parameters
    intervals = intervals.split(",") # Split the string in a list
    for interval in intervals:       # For each interval in the list, check the file
        #print(interval)
        regex = re.compile(r'(?:s.........' + str(interval) + ')..._')
        finder = re.findall(regex, path)
        # If "matches" is "0", it is not from a desired interval. If it is "1", process the file	
        matches = len(finder)
        # If it is from a desired minute, exit verification loop
        if (matches == 1): break
    if (matches == 0): # After the loop, if "matches" is "0", the file is not from a desired interval
        print("This file is not from an interval that should be processed. Exiting script.")
        # Put the processed file on the log
        import datetime # Basic Date and Time types
        with open(main  + '/Logs/gnc_log_' + str(datetime.datetime.now())[0:10] + '.txt', 'a') as log:
            log.write(str(datetime.datetime.now()))
            log.write('\n')
            log.write(path + '\n')
            log.write('\n')
        quit()
    #---------------------------------------------------------------------------------------------  

    # Remove the composite id
    path_proc = path_ch #path[:-4]

    # Read the image
    file = Dataset(path_proc)

    # Read the satellite 
    satellite = getattr(file, 'platform_ID')

    # Read the band number
    band = str(file.variables['band_id'][0]).zfill(2)

    # Product naming
    product = "B" + band

    # Add "SEC" to the product name to identify that is a sector product
    #product = product

    # Desired resolution
    resolution = 0.5

    # Band Wavelength
    wavelength   = file.variables['band_wavelength'][0]
    units        = file.variables['band_wavelength'].units
    b_wavelength = '[' + str(wavelength) + ' ' + units + ']' 

    # Read the resolution
    band_resolution_km = getattr(file, 'spatial_resolution')
    band_resolution_km = float(band_resolution_km[:band_resolution_km.find("km")])

    # Division factor to reduce image size
    f = math.ceil(float(resolution / band_resolution_km))

    # Read the central longitude
    longitude = file.variables['goes_imager_projection'].longitude_of_projection_origin

    # Read the semi major axis
    a = file.variables['goes_imager_projection'].semi_major_axis

    # Read the semi minor axis
    b = file.variables['goes_imager_projection'].semi_minor_axis

    # Calculate the image extent 
    h = file.variables['goes_imager_projection'].perspective_point_height
    x1 = file.variables['x_image_bounds'][0] * h 
    x2 = file.variables['x_image_bounds'][1] * h 
    y1 = file.variables['y_image_bounds'][1] * h 
    y2 = file.variables['y_image_bounds'][0] * h 

    # Getting the file time and date
    from datetime import datetime, timedelta
    add_seconds = int(file.variables['time_bounds'][0])
    date = datetime(2000,1,1,12) + timedelta(seconds=add_seconds)
    date_formated = date.strftime('%Y-%m-%d %H:%M UTC')
    date_file = date.strftime('%Y%m%d%H%M')
    year = date.strftime('%Y')
    month = date.strftime('%m')
    day = date.strftime('%d')
    hour = date.strftime('%H')
    minutes = date.strftime('%M')

    # Choose the visualization extent (min lon, min lat, max lon, max lat)
    extent = [float(Domain[0]), float(Domain[1]), float(Domain[2]), float(Domain[3])]

    # Variable to remap
    variable = "CMI"

    # Call the reprojection funcion
    grid = remap(path_proc, variable, extent, resolution, h, a, b, longitude, x1, y1, x2, y2)

    # Read the data returned by the function 
    data = grid.ReadAsArray()

    #---------------------------------------------------------------------------------------------
    #---------------------------------------------------------------------------------------------
    print('Plotting image...')

    if int(band) <= 6:
        # Converts a CPT file to be used in Python
        cpt = loadCPT(main + '/Colortables/Square Root Visible Enhancement.cpt')
        cmap = LinearSegmentedColormap('cpt', cpt)
        vmin = 0.0
        vmax = 1.0
        thick_interval = 0.1
    elif int(band) == 7:
        # Converts a CPT file to be used in Python
        cpt = loadCPT(main + '/Colortables/SVGAIR2_TEMP.cpt')
        cmap = LinearSegmentedColormap('cpt', cpt) 
        data -= 273.15
        vmin = -112.15
        vmax = 56.85
        thick_interval = 10.0
    elif int(band) > 7 and int(band) < 11:
        # Converts a CPT file to be used in Python
        cpt = loadCPT(main + '/Colortables/SVGAWVX_TEMP.cpt')
        cmap = LinearSegmentedColormap('cpt', cpt) 
        data -= 273.15
        vmin = -112.15
        vmax = 56.85
        thick_interval = 10.0
    elif int(band) > 10:# and int(band) < 14:
        # Converts a CPT file to be used in Python
        cpt = loadCPT(main + '/Colortables/IR4AVHRR6.cpt')   
        cmap = LinearSegmentedColormap('cpt', cpt) 
        data -= 273.15    
        vmin = -103.0
        vmax = 84.0
        thick_interval = 10.0
    '''
    elif int(band) == 14:
        # Converts a CPT file to be used in Python
        cpt = loadCPT(main + '/Colortables/SVGAIR_TEMP.cpt')   
        cmap = LinearSegmentedColormap('cpt', cpt) 
        data -= 273.15    
        vmin = -112.15
        vmax = 56.85
        thick_interval = 10.0
    elif int(band) == 15:
        # Converts a CPT file to be used in Python
        cpt = loadCPT(main + '/Colortables/SVGAIR_TEMP.cpt')   
        cmap = LinearSegmentedColormap('cpt', cpt) 
        data -= 273.15    
        vmin = -112.15
        vmax = 56.85
        thick_interval = 10.0
    '''   
    #---------------------------------------------------------------------------------------------
    #---------------------------------------------------------------------------------------------    
    # Plot configuration
    plot_config = {
    "resolution": band_resolution_km, 
    "dpi": 150, 
    "states_color": 'gold',
    "states_width": data.shape[0] * 0.0004, 
    "countries_color": 'w',
    "countries_width": data.shape[0] * 0.0004,
    "continents_color": 'cyan',
    "continents_width": data.shape[0] * 0.0003,
    "grid_color": 'white',
    "grid_width": data.shape[0] * 0.00025,
    "grid_interval": 5.0,
    "vmin": vmin, 
    "vmax": vmax,
    "cmap": cmap,
    "title_text": "GOES-" + satellite[1:3] + " Band " + band,
    "title_size": int(data.shape[1] * 0.009),
    "title_x_offset": int(data.shape[1] * 0.01),
    "title_y_offset": data.shape[0] - int(data.shape[0] * 0.016), 
    "thick_interval": thick_interval,
    "cbar_labelsize": int(data.shape[0] * 0.006),
    "cbar_labelpad": -int(data.shape[0] * 0),
    "file_name_id_1": satellite, 
    "file_name_id_2": product 
    }
    #---------------------------------------------------------------------------------------------
    #---------------------------------------------------------------------------------------------
    # Choose the plot size (width x height, in inches)
    fig = plt.figure(figsize=(data.shape[1]/float(plot_config["dpi"]), data.shape[0]/float(plot_config["dpi"])), dpi=plot_config["dpi"])

    # Define the projection
    proj = ccrs.PlateCarree()

    # Use the PlateCarree projection in cartopy
    ax = plt.axes([0, 0, 1, 1], projection=proj)
    ax.set_extent([extent[0], extent[2], extent[1], extent[3]], ccrs.PlateCarree())

    # Define the image extent
    img_extent = [extent[0], extent[2], extent[1], extent[3]]

    # Plot the image
    img = ax.imshow(data, vmin=plot_config["vmin"], vmax=plot_config["vmax"], extent=img_extent, origin='upper', cmap=plot_config["cmap"], zorder=1)

    # To put colorbar inside picture
    #axins1 = inset_axes(ax, width="100%", height="1%", loc='lower center', borderpad=0.0)
    cax = fig.add_axes([0.,0.,1.,.015])

    # Add states and provinces
    shapefile = list(shpreader.Reader(main + '/Shapefile/Peru/Departamentos/Limite_Departamental/DEPARTAMENTOS.shp').geometries())
    ax.add_geometries(shapefile, ccrs.PlateCarree(), edgecolor=plot_config["states_color"],facecolor='none', linewidth=plot_config["states_width"], zorder=3)

    # Add countries
    shapefile = list(shpreader.Reader(main + '/Shapefile/Sudamerica/sudamerica.shp').geometries())
    ax.add_geometries(shapefile, ccrs.PlateCarree(), edgecolor=plot_config["countries_color"],facecolor='none', linewidth=plot_config["countries_width"], zorder=2)

    # Add continents
    #shapefile = list(shpreader.Reader(main_dir + '/Shapefiles/ne_10m_coastline.shp').geometries())
    #ax.add_geometries(shapefile, ccrs.PlateCarree(), edgecolor=plot_config["continents_color"],facecolor='none', linewidth=plot_config["continents_width"], zorder=4)

    # Add coastlines, borders and gridlines
    ax.gridlines(color=plot_config["grid_color"], alpha=0.5, linestyle='--', linewidth=plot_config["grid_width"], xlocs=np.arange(-180, 180, plot_config["grid_interval"]), ylocs=np.arange(-180, 180, plot_config["grid_interval"]), draw_labels=False, zorder=5)

    # Remove the outline border
    #ax.outline_patch.set_visible(False)

    #------------------------------------------------------------------------------------------------------
    #------------------------------------------------------------------------------------------------------
    # Add labels to specific coordinates
    '''
    import configparser
    conf = configparser.ConfigParser()
    if (satellite == 'G16'):
        conf.read(main_dir + '/Utils/Labels/labels_g16.ini')
    elif (satellite == 'G17'):
        conf.read(main_dir + '/Utils/Labels/labels_g17.ini')

    labels, city_lons, city_lats, x_offsets, y_offsets, sizes, colors, marker_types, marker_colors, marker_sizes = [],[],[],[],[],[],[],[],[],[]

    for each_section in conf.sections():
        for (each_key, each_val) in conf.items(each_section):
            if (each_key == 'label'): labels.append(each_val)
            if (each_key == 'lon'): city_lons.append(float(each_val))
            if (each_key == 'lat'): city_lats.append(float(each_val))
            if (each_key == 'x_offset'): x_offsets.append(float(each_val))
            if (each_key == 'y_offset'): y_offsets.append(float(each_val))
            if (each_key == 'size'): sizes.append(int(each_val))
            if (each_key == 'color'): colors.append(each_val)
            if (each_key == 'marker_type'): marker_types.append(each_val)
            if (each_key == 'marker_color'): marker_colors.append(each_val)
            if (each_key == 'marker_size'): marker_sizes.append(each_val)

    import matplotlib.patheffects as PathEffects
    for label, xpt, ypt, x_offset, y_offset, size, col, mtype, mcolor, msize in zip(labels, city_lons, city_lats, x_offsets, y_offsets, sizes, colors, marker_types, marker_colors, marker_sizes):
        ax.plot(xpt, ypt, str(mtype), color=str(mcolor), markersize=int(msize), transform=ccrs.Geodetic(), markeredgewidth=1.0, markeredgecolor=(0, 0, 0, 1), zorder=10)
        txt = ax.text(xpt+x_offset , ypt+y_offset, label, fontsize=int(size), fontweight='bold', color=str(col), transform=ccrs.Geodetic(), zorder=11)
        txt.set_path_effects([PathEffects.withStroke(linewidth=2, foreground='black')])
    #------------------------------------------------------------------------------------------------------
    #------------------------------------------------------------------------------------------------------
    '''
    # Add logos / images to the plot
    my_logo = plt.imread(main + '/Logo/logo_1.png')
    newax = fig.add_axes([0.01, 0.03, 0.10, 0.10], anchor='SW', zorder=12) #  [left, bottom, width, height]. All quantities are in fractions of figure width and height.
    newax.imshow(my_logo)
    newax.axis('off')

    # Add logos / images to the plot
    my_logo = plt.imread(main + '/Logo/logo_COMOP.png')
    newax = fig.add_axes([0.8, 0.973, 0.027, 0.027], anchor='NE', zorder=13) #  [left, bottom, width, height]. All quantities are in fractions of figure width and height.
    newax.imshow(my_logo)
    newax.axis('off')

    # Add a colorbar
    ticks = np.arange(plot_config["vmin"], plot_config["vmax"], plot_config["thick_interval"]).tolist()     
    ticks = plot_config["thick_interval"] * np.round(np.true_divide(ticks,plot_config["thick_interval"]))
    ticks = ticks[1:]
    cb = fig.colorbar(img, cax=cax, orientation="horizontal", ticks=ticks)
    cb.outline.set_visible(False)
    cb.ax.tick_params(width = 0)
    cb.ax.xaxis.set_tick_params(pad=plot_config["cbar_labelpad"])
    cb.ax.xaxis.set_ticks_position('top')
    cb.ax.tick_params(axis='x', colors='w', labelsize=plot_config["cbar_labelsize"])
    #---------------------------------------------------------------------------------------------

    from matplotlib.patches import Rectangle
    # Choose the visualization extent (min lon, min lat, max lon, max lat)
    min_lon = extent[0]; max_lon = extent[2]; min_lat = extent[1]; max_lat = extent[3]

    # Add a black rectangle in the bottom to insert the image description
    lon_difference = (min_lon - max_lon)
    rect = Rectangle((max_lon, max_lat), lon_difference, lon_difference * 0.03,
                     alpha=1,
                     zorder=13,
                     facecolor='k')
    ax.add_patch(rect)

    # Define an institution name
    Institution = "COMOP | DIRMA"

    # Define a title
    local = date - timedelta(hours=5)
    local_formated = local.strftime('Local LIM %H:%M hrs.')
    desc  = getattr(file, 'title')[7:80]
    sat   = getattr(file, 'orbital_slot')
    Title = sat + ' ABI ' + "B" + band + ' ' + b_wavelength + ' ' + date_formated + ' (' + local_formated + ')'

    # Add the image description inside the black rectangle
    lat_difference = (min_lat - max_lat) # Max lat - Min lat
    ax.text(min_lon, max_lat + lat_difference * 0.015, Title,       horizontalalignment='left', color = 'white',       size=plot_config["title_size"],weight='normal',zorder=14)
    ax.text(max_lon, max_lat + lat_difference * 0.015, Institution, horizontalalignment='right',color = 'deepskyblue', size=plot_config["title_size"], weight='demi',zorder=14)
    #---------------------------------------------------------------------------------------------

    # Create the satellite out_DATA  directory if it doesn't exist
    out_dir   = f'{out_DATA}/{satellite}/{Region}/{product}/'; os.makedirs(out_dir, exist_ok=True)  
    file_name = plot_config["file_name_id_1"] + "_" + plot_config["file_name_id_2"] + "_" + Region + "_" + date_file
    new__name = plot_config["file_name_id_1"] + "_" + plot_config["file_name_id_2"] + "_" + Region + "_lasted"

    # Save the image
    from PIL import Image
    plt.savefig(out_dir + '/' + file_name + '.jpg', dpi=plot_config["dpi"], format="jpg",pil_kwargs={'quality': 30})


    #---------------------------------------------------------------------------------------------
    # SUBIR DROPBOX
    #---------------------------------------------------------------------------------------------
    # Create the product out_DATA  directory if it doesn't exist
    dir_upload = Dropbox + satellite + '/' + Region 
    os.makedirs(dir_upload, exist_ok=True)

    plt.savefig(dir_upload + '/' + new__name + '.jpg', dpi=plot_config["dpi"], format="jpg",pil_kwargs={'quality': 30})
    '''
    #---------------------------------------------------------------------------------------------
    # COMPARTIR RED LOCAL
    #---------------------------------------------------------------------------------------------
    ip_share   = '192.168.1.11'
    dir_linux  = '/run/user/1000/gvfs/'
    dir_windws = F'documentos/IMAGENES_DIRMA/{satellite}/{Region}/{product}/'
    path_share = f'{dir_linux}smb-share:server={ip_share},share={dir_windws}'


    try:
        os.makedirs(path_share, exist_ok=True)
        # Convert to .JPG
        from PIL import Image
        im = Image.open(out_dir + file_name + '.png')
        im = im.convert('RGB')
        im.save(path_share + new__name + '.jpg', quality=80)
        #os.remove(out_dir + file_name + '.png')
    except:
        print('No hay Conexion con servidor local.')
        pass
    '''   
    #---------------------------------------------------------------------------------------------
    #---------------------------------------------------------------------------------------------
    print('Limpiando...') 
    # Eliminar el archivo pasados
    def removeFields(path, days=1):
        limit = t.time() - days * 86400
        count = 0

        for f in os.listdir(path):
            pathFile=os.path.join(path, f)
            if os.path.isfile(pathFile) and os.stat(pathFile).st_mtime < limit:
                try:
                    os.remove(pathFile)
                    count+=1
                except:
                    pass
        return count 

    removeFields(out_dir)

    # Delete aux files           
    os.remove(path_proc +'.aux.xml')
    from PIL import Image
    from pathlib import Path

    def gif_comprimido_ligero(carpeta_imagenes,
                            nombre_salida="GOES_liviano.gif",
                            extension=".jpg",
                            num_imagenes=10,
                            duracion=0.4,
                            escala=0.4,
                            colores=128,
                            aplicar_dither=False):
        """
        Genera una animación .GIF liviana a partir de las últimas imágenes.

        Parámetros:
        - carpeta_imagenes: carpeta con imágenes (.jpg, .png)
        - nombre_salida: nombre del GIF a exportar
        - extension: tipo de imagen (por defecto ".jpg")
        - num_imagenes: cuántas imágenes usar (últimas por fecha)
        - duracion: duración de cada frame (segundos)
        - escala: factor de reducción (ej. 0.5 para 50%)
        - colores: número máximo de colores (máx. 256)
        - aplicar_dither: aplicar dithering (True/False)
        """
        carpeta = Path(carpeta_imagenes)
        imagenes = sorted(
            [f for f in carpeta.glob(f"*{extension}")],
            key=lambda f: f.stat().st_mtime,
            reverse=True
        )[:num_imagenes]

        imagenes = sorted(imagenes)  # orden cronológico
        if not imagenes:
            print("⚠️ No se encontraron imágenes.")
            return

        frames = []
        for img_path in imagenes:
            with Image.open(img_path) as img:
                img = img.convert("RGB")
                if escala != 1.0:
                    new_size = (int(img.width * escala), int(img.height * escala))
                    img = img.resize(new_size, Image.LANCZOS)

                img = img.quantize(colors=colores, method=Image.MEDIANCUT,
                                dither=Image.FLOYDSTEINBERG if aplicar_dither else Image.NONE)
                frames.append(img.copy())

        salida = nombre_salida
        frames[0].save(
            salida,
            save_all=True,
            append_images=frames[1:],
            duration=int(duracion * 1000),
            loop=0,
            optimize=True,
            disposal=2
        )
        print(f"✅ GIF comprimido exportado: {salida}")

    path_anim = f"{dir_upload}/Animacion" ;os.makedirs(path_anim, exist_ok=True)

    gif_comprimido_ligero(
        carpeta_imagenes=out_dir,
        nombre_salida=f"{path_anim}/G19_{product}_{Region}_10_times_steps.gif",
        extension=".jpg",
        escala=0.2,
        colores=256,
        aplicar_dither=False
    )
    #---------------------------------------------------------------------------------------------
    #---------------------------------------------------------------------------------------------
    # Put the processed file on the log

    ttotal = round((t.time() - start),2)
    import datetime # Basic Date and Time types
    dir_logs  = main + '/Logs' ; os.makedirs(dir_logs, exist_ok=True)
    name_file = 'goes_log_' + date.strftime('%Y%m%dT%H%M') + '.txt'

    with open(main + '/Logs/gnc_log_' + str(datetime.datetime.now())[0:10] + '.txt', 'a') as log:
         log.write('==========================================================================\n')
         log.write('Date & Time: ' + str(datetime.datetime.now()) + '\n')
         log.write('Product: Band ' + band + '\n')
         log.write('root: ' + in_DATA  + '/' + 'B' + band + '\n')
         log.write('file: ' + path_proc[79:] + '\n')
         log.write('Min Lon: ' + str(float(Domain[0])) + '\n')
         log.write('Max Lon: ' + str(float(Domain[1])) + '\n')
         log.write('Min Lat: ' + str(float(Domain[2])) + '\n')
         log.write('Max Lat: ' + str(float(Domain[3])) + '\n')
         log.write('Total processing time: ' + str(ttotal) + ' seconds.\n')
    #---------------------------------------------------------------------------------------------
    #---------------------------------------------------------------------------------------------



