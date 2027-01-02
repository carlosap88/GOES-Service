#######################################################################################################
# LICENSE
# Copyright (C) 2021 - INPE - NATIONAL INSTITUTE FOR SPACE RESEARCH - BRAZIL
# This program is free software: you can redistribute it and/or modify it under the terms of the GNU 
# General Public License as published by the Free Software Foundation, either version 3 of the License, 
# or (at your option) any later version.
# This program is distributed in the hope that it will be useful, but WITHOUT ANY WARRANTY; without 
# even the implied warranty of MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the GNU General 
# Public License for more details.
# You should have received a copy of the GNU General Public License along with this program. 
# If not, see http://www.gnu.org/licenses/.
#######################################################################################################
__author__ = "Diego Souza"
__copyright__ = "Copyright (C) 2021 - INPE - NATIONAL INSTITUTE FOR SPACE RESEARCH - BRAZIL"
__credits__ = ["Diego Souza", "Douglas Uba"]
__license__ = "GPL"
__version__ = "2.5.0"
__maintainer__ = "Diego Souza"
__email__ = "diego.souza@inpe.br"
__status__ = "Production"
#------------------------------------------------------------------------------------------------------
#------------------------------------------------------------------------------------------------------
# Required modules
from netCDF4 import Dataset
from osgeo import osr
from osgeo import gdal
#---------------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------------
def exportImage(image,path):
    driver = gdal.GetDriverByName('netCDF')
    return driver.CreateCopy(path,image,0)
#---------------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------------
def getGeoT(extent, nlines, ncols):
    # Compute resolution based on data dimension
    resx = (extent[2] - extent[0]) / ncols
    resy = (extent[3] - extent[1]) / nlines
    return [extent[0], resx, 0, extent[3] , 0, -resy]
#---------------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------------
def getScaleOffset(path, variable):
    nc = Dataset(path, mode='r')
    
    if (variable == "BCM") or (variable == "Phase") or (variable == "Smoke") or (variable == "Dust") or (variable == "Mask") or (variable == "Power"): 
        scale  = 1
        offset = 0     
    else:
        scale = nc.variables[variable].scale_factor
        offset = nc.variables[variable].add_offset
    nc.close()
        
    return scale, offset
#---------------------------------------------------------------------------------------------
#---------------------------------------------------------------------------------------------    
def remap(path, variable, extent, resolution, h, a, b, longitude, x1, y1, x2, y2):
    """Compatibility adapter for historical scripts that require a GDAL raster.

    GOES-Service does not import this module. Navigation comes from the source
    file, so packed fill values can never be cast into valid unsigned radiances.
    """
    from pathlib import Path
    from goes_service.products.common.remap import read_projection, remap_variable

    source = Path(path)
    data = remap_variable(source, variable, extent, resolution, read_projection(source))
    rows, cols = data.shape
    grid = gdal.GetDriverByName('MEM').Create('grid', cols, rows, 1, gdal.GDT_Float32)
    target = osr.SpatialReference()
    target.ImportFromEPSG(4326)
    grid.SetProjection(target.ExportToWkt())
    grid.SetGeoTransform(getGeoT(extent, rows, cols))
    band = grid.GetRasterBand(1)
    band.SetNoDataValue(float('nan'))
    band.WriteArray(data)
    return grid
